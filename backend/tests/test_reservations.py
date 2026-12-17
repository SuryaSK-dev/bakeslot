"""Moto-backed tests for BakeSlot DynamoDB reservations and POST /orders handler."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from unittest.mock import patch

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

from bakeslot.models import IST, FailureReason
from bakeslot.orders_handler import lambda_handler
from bakeslot.reservations import ReservationOutcome, reserve_order

TABLE_NAME = "bakeslot-test-table"


def ist(hour: int, minute: int, day: int = 24) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=IST)


def _create_table(client: Any) -> None:
    client.create_table(
        TableName=TABLE_NAME,
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": "PK", "AttributeType": "S"},
            {"AttributeName": "SK", "AttributeType": "S"},
            {"AttributeName": "GSI1PK", "AttributeType": "S"},
            {"AttributeName": "GSI1SK", "AttributeType": "S"},
        ],
        KeySchema=[
            {"AttributeName": "PK", "KeyType": "HASH"},
            {"AttributeName": "SK", "KeyType": "RANGE"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "GSI1",
                "KeySchema": [
                    {"AttributeName": "GSI1PK", "KeyType": "HASH"},
                    {"AttributeName": "GSI1SK", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
    )


@pytest.fixture()
def ddb_client():
    with mock_aws():
        client = boto3.client("dynamodb", region_name="ap-south-1")
        _create_table(client)
        yield client


class TestReservations:
    def test_single_transaction_writes_order_idem_key_and_all_slots_with_condition(self, ddb_client: Any) -> None:
        recorded_calls: list[list[dict[str, Any]]] = []
        real_transact = ddb_client.transact_write_items

        def spy_transact(*, TransactItems: list[dict[str, Any]], **kwargs: Any) -> Any:
            recorded_calls.append(TransactItems)
            return real_transact(TransactItems=TransactItems, **kwargs)

        with patch.object(ddb_client, "transact_write_items", side_effect=spy_transact):
            res = reserve_order(
                client=ddb_client,
                table_name=TABLE_NAME,
                idempotency_key="req-001",
                due=ist(18, 0),
                now=ist(10, 0),
                product="chocolate cake",
                customisation="Happy Birthday",
                order_id="ord-001",
            )

        assert res.outcome == ReservationOutcome.RESERVED
        assert res.idempotent_replay is False
        assert res.order is not None
        assert res.order.order_id == "ord-001"

        # 1 order + 1 idempotency key + 10 slots (prep 2 + bake 3 + decorate 3 + ride 2) = 12 items
        assert len(recorded_calls) == 1
        transact_items = recorded_calls[0]
        assert len(transact_items) == 12
        assert all(item["Put"]["ConditionExpression"] == "attribute_not_exists(PK)" for item in transact_items)

        # Verify DynamoDB contents directly
        order_item = ddb_client.get_item(
            TableName=TABLE_NAME,
            Key={"PK": {"S": "ORDER#ord-001"}, "SK": {"S": "META"}},
        )["Item"]
        assert order_item["status"]["S"] == "Confirmed"
        assert order_item["product"]["S"] == "chocolate cake"
        assert order_item["GSI1PK"]["S"] == "DAY#2026-12-24"

        idem_item = ddb_client.get_item(
            TableName=TABLE_NAME,
            Key={"PK": {"S": "IDEM#req-001"}, "SK": {"S": "META"}},
        )["Item"]
        assert idem_item["order_id"]["S"] == "ord-001"

        day_slots = ddb_client.query(
            TableName=TABLE_NAME,
            KeyConditionExpression="PK = :pk",
            ExpressionAttributeValues={":pk": {"S": "DAY#2026-12-24"}},
        )["Items"]
        assert len(day_slots) == 10

    def test_same_idempotency_key_twice_returns_same_order(self, ddb_client: Any) -> None:
        first = reserve_order(
            client=ddb_client,
            table_name=TABLE_NAME,
            idempotency_key="dup-key",
            due=ist(18, 0),
            now=ist(10, 0),
            order_id="ord-first",
        )
        second = reserve_order(
            client=ddb_client,
            table_name=TABLE_NAME,
            idempotency_key="dup-key",
            due=ist(18, 0),
            now=ist(10, 0),
            order_id="ord-should-not-be-used",
        )

        assert first.outcome == ReservationOutcome.RESERVED
        assert first.idempotent_replay is False
        assert second.outcome == ReservationOutcome.RESERVED
        assert second.idempotent_replay is True
        assert second.order == first.order

        # Only one order item exists
        orders = ddb_client.query(
            TableName=TABLE_NAME,
            IndexName="GSI1",
            KeyConditionExpression="GSI1PK = :pk",
            ExpressionAttributeValues={":pk": {"S": "DAY#2026-12-24"}},
        )["Items"]
        assert len(orders) == 1

    def test_taken_slot_precheck_writes_nothing_and_returns_conflict_with_next_slot(self, ddb_client: Any) -> None:
        first = reserve_order(
            client=ddb_client,
            table_name=TABLE_NAME,
            idempotency_key="k1",
            due=ist(18, 0),
            now=ist(10, 0),
            order_id="ord-1",
        )
        assert first.outcome == ReservationOutcome.RESERVED

        second = reserve_order(
            client=ddb_client,
            table_name=TABLE_NAME,
            idempotency_key="k2",
            due=ist(18, 0),
            now=ist(10, 0),
            order_id="ord-2",
        )

        assert second.outcome == ReservationOutcome.CONFLICT
        assert second.reason == FailureReason.RIDER_BUSY
        assert second.alternative_plan is not None
        assert second.alternative_plan.due == ist(18, 30)

        # Nothing written for ord-2 or k2
        assert "Item" not in ddb_client.get_item(
            TableName=TABLE_NAME, Key={"PK": {"S": "ORDER#ord-2"}, "SK": {"S": "META"}}
        )
        assert "Item" not in ddb_client.get_item(
            TableName=TABLE_NAME, Key={"PK": {"S": "IDEM#k2"}, "SK": {"S": "META"}}
        )

    def test_concurrent_race_on_transact_write_writes_nothing_and_returns_next_free_time(
        self, ddb_client: Any
    ) -> None:
        # Simulate race: calendar check sees empty kitchen, then another request grabs 18:00
        # right before ord-loser executes TransactWriteItems.
        real_transact = ddb_client.transact_write_items
        race_triggered = False

        def racing_transact(*, TransactItems: list[dict[str, Any]], **kwargs: Any) -> Any:
            nonlocal race_triggered
            if not race_triggered:
                race_triggered = True
                # Winner sneaks in and reserves 18:00 first using real_transact.
                with patch.object(ddb_client, "transact_write_items", side_effect=real_transact):
                    winner = reserve_order(
                        client=ddb_client,
                        table_name=TABLE_NAME,
                        idempotency_key="winner-key",
                        due=ist(18, 0),
                        now=ist(10, 0),
                        order_id="ord-winner",
                    )
                    assert winner.outcome == ReservationOutcome.RESERVED
            return real_transact(TransactItems=TransactItems, **kwargs)

        with patch.object(ddb_client, "transact_write_items", side_effect=racing_transact):
            loser = reserve_order(
                client=ddb_client,
                table_name=TABLE_NAME,
                idempotency_key="loser-key",
                due=ist(18, 0),
                now=ist(10, 0),
                order_id="ord-loser",
            )

        assert loser.outcome == ReservationOutcome.CONFLICT
        assert loser.reason == FailureReason.RIDER_BUSY
        assert loser.alternative_plan is not None
        assert loser.alternative_plan.due == ist(18, 30)

        # Winner exists; loser wrote nothing at all (order, idempotency key, or slots).
        assert "Item" in ddb_client.get_item(
            TableName=TABLE_NAME, Key={"PK": {"S": "ORDER#ord-winner"}, "SK": {"S": "META"}}
        )
        assert "Item" not in ddb_client.get_item(
            TableName=TABLE_NAME, Key={"PK": {"S": "ORDER#ord-loser"}, "SK": {"S": "META"}}
        )
        assert "Item" not in ddb_client.get_item(
            TableName=TABLE_NAME, Key={"PK": {"S": "IDEM#loser-key"}, "SK": {"S": "META"}}
        )

    def test_retries_transaction_conflict_with_exponential_backoff(self, ddb_client: Any) -> None:
        real_transact = ddb_client.transact_write_items
        attempts = 0
        sleeps: list[float] = []

        def flaky_transact(*, TransactItems: list[dict[str, Any]], **kwargs: Any) -> Any:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise ClientError(
                    {"Error": {"Code": "TransactionConflictException", "Message": "Conflict"}},
                    "TransactWriteItems",
                )
            if attempts == 2:
                raise ClientError(
                    {
                        "Error": {"Code": "TransactionCanceledException", "Message": "Canceled"},
                        "CancellationReasons": [{"Code": "TransactionConflict"}],
                    },
                    "TransactWriteItems",
                )
            return real_transact(TransactItems=TransactItems, **kwargs)

        with patch.object(ddb_client, "transact_write_items", side_effect=flaky_transact):
            res = reserve_order(
                client=ddb_client,
                table_name=TABLE_NAME,
                idempotency_key="retry-key",
                due=ist(18, 0),
                now=ist(10, 0),
                order_id="ord-retry",
                max_retries=4,
                base_backoff_seconds=0.1,
                sleep_fn=sleeps.append,
            )

        assert res.outcome == ReservationOutcome.RESERVED
        assert attempts == 3
        assert len(sleeps) == 2

    def test_replan_retries_same_due_when_slot_condition_fails_but_same_due_still_feasible(
        self, ddb_client: Any
    ) -> None:
        # Race: while ord-b plans due=18:00 (decorate 16:45-17:30, bake 15:00-15:45),
        # ord-a grabs due=17:30 (rider 17:00-17:30, decorate 16:15-17:00, bake 14:30-15:15),
        # overlapping ord-b's decorate (16:45-17:00) and bake (15:00-15:15).
        # Rechecking due=18:00 is STILL feasible (decorate 15:30-16:15, bake 13:45-14:30, prep 13:15-13:45),
        # so reserve_order should retry and reserve 18:00 rather than returning 409.
        real_transact = ddb_client.transact_write_items
        race_triggered = False

        def racing_transact(*, TransactItems: list[dict[str, Any]], **kwargs: Any) -> Any:
            nonlocal race_triggered
            if not race_triggered:
                race_triggered = True
                with patch.object(ddb_client, "transact_write_items", side_effect=real_transact):
                    winner = reserve_order(
                        client=ddb_client,
                        table_name=TABLE_NAME,
                        idempotency_key="ord-a-key",
                        due=ist(17, 30),
                        now=ist(10, 0),
                        order_id="ord-a",
                    )
                    assert winner.outcome == ReservationOutcome.RESERVED
            return real_transact(TransactItems=TransactItems, **kwargs)

        with patch.object(ddb_client, "transact_write_items", side_effect=racing_transact):
            res = reserve_order(
                client=ddb_client,
                table_name=TABLE_NAME,
                idempotency_key="ord-b-key",
                due=ist(18, 0),
                now=ist(10, 0),
                order_id="ord-b",
            )

        assert res.outcome == ReservationOutcome.RESERVED
        assert res.order is not None
        assert res.order.order_id == "ord-b"
        assert res.order.due == ist(18, 0)

    def test_same_idempotency_key_different_params_returns_mismatch(self, ddb_client: Any) -> None:
        first = reserve_order(
            client=ddb_client,
            table_name=TABLE_NAME,
            idempotency_key="strict-key",
            due=ist(18, 0),
            now=ist(10, 0),
            product="cake",
            customisation="Happy Birthday",
            order_id="ord-strict-1",
        )
        assert first.outcome == ReservationOutcome.RESERVED

        diff_due = reserve_order(
            client=ddb_client,
            table_name=TABLE_NAME,
            idempotency_key="strict-key",
            due=ist(19, 0),
            now=ist(10, 0),
            product="cake",
            customisation="Happy Birthday",
        )
        diff_product = reserve_order(
            client=ddb_client,
            table_name=TABLE_NAME,
            idempotency_key="strict-key",
            due=ist(18, 0),
            now=ist(10, 0),
            product="chocolate cake",
            customisation="Happy Birthday",
        )
        diff_custom = reserve_order(
            client=ddb_client,
            table_name=TABLE_NAME,
            idempotency_key="strict-key",
            due=ist(18, 0),
            now=ist(10, 0),
            product="cake",
            customisation="Congrats",
        )

        assert diff_due.outcome.value == "IDEMPOTENCY_MISMATCH"
        assert diff_product.outcome.value == "IDEMPOTENCY_MISMATCH"
        assert diff_custom.outcome.value == "IDEMPOTENCY_MISMATCH"
        assert 0.1 <= sleeps[0] <= 0.2
        assert 0.2 <= sleeps[1] <= 0.3

    def test_raises_after_exhausting_transaction_conflict_retries(self, ddb_client: Any) -> None:
        sleeps: list[float] = []
        conflict_err = ClientError(
            {"Error": {"Code": "TransactionConflictException", "Message": "Persistent conflict"}},
            "TransactWriteItems",
        )

        with patch.object(ddb_client, "transact_write_items", side_effect=conflict_err):
            with pytest.raises(ClientError):
                reserve_order(
                    client=ddb_client,
                    table_name=TABLE_NAME,
                    idempotency_key="fail-key",
                    due=ist(18, 0),
                    now=ist(10, 0),
                    max_retries=2,
                    base_backoff_seconds=0.01,
                    sleep_fn=sleeps.append,
                )

        assert len(sleeps) == 2

    def test_replan_retries_same_due_when_slot_condition_fails_but_same_due_still_feasible(
        self, ddb_client: Any
    ) -> None:
        # Race: while ord-b plans due=18:00 (decorate 16:45-17:30, bake 15:00-15:45),
        # ord-a grabs due=17:30 (rider 17:00-17:30, decorate 16:15-17:00, bake 14:30-15:15),
        # overlapping ord-b's decorate (16:45-17:00) and bake (15:00-15:15).
        # Rechecking due=18:00 is STILL feasible (decorate 15:30-16:15, bake 13:45-14:30, prep 13:15-13:45),
        # so reserve_order should retry and reserve 18:00 rather than returning 409.
        real_transact = ddb_client.transact_write_items
        race_triggered = False

        def racing_transact(*, TransactItems: list[dict[str, Any]], **kwargs: Any) -> Any:
            nonlocal race_triggered
            if not race_triggered:
                race_triggered = True
                with patch.object(ddb_client, "transact_write_items", side_effect=real_transact):
                    winner = reserve_order(
                        client=ddb_client,
                        table_name=TABLE_NAME,
                        idempotency_key="ord-a-key",
                        due=ist(17, 30),
                        now=ist(10, 0),
                        order_id="ord-a",
                    )
                    assert winner.outcome == ReservationOutcome.RESERVED
            return real_transact(TransactItems=TransactItems, **kwargs)

        with patch.object(ddb_client, "transact_write_items", side_effect=racing_transact):
            res = reserve_order(
                client=ddb_client,
                table_name=TABLE_NAME,
                idempotency_key="ord-b-key",
                due=ist(18, 0),
                now=ist(10, 0),
                order_id="ord-b",
            )

        assert res.outcome == ReservationOutcome.RESERVED
        assert res.order is not None
        assert res.order.order_id == "ord-b"
        assert res.order.due == ist(18, 0)

    def test_same_idempotency_key_different_params_returns_mismatch(self, ddb_client: Any) -> None:
        first = reserve_order(
            client=ddb_client,
            table_name=TABLE_NAME,
            idempotency_key="strict-key",
            due=ist(18, 0),
            now=ist(10, 0),
            product="cake",
            customisation="Happy Birthday",
            order_id="ord-strict-1",
        )
        assert first.outcome == ReservationOutcome.RESERVED

        diff_due = reserve_order(
            client=ddb_client,
            table_name=TABLE_NAME,
            idempotency_key="strict-key",
            due=ist(19, 0),
            now=ist(10, 0),
            product="cake",
            customisation="Happy Birthday",
        )
        diff_product = reserve_order(
            client=ddb_client,
            table_name=TABLE_NAME,
            idempotency_key="strict-key",
            due=ist(18, 0),
            now=ist(10, 0),
            product="chocolate cake",
            customisation="Happy Birthday",
        )
        diff_custom = reserve_order(
            client=ddb_client,
            table_name=TABLE_NAME,
            idempotency_key="strict-key",
            due=ist(18, 0),
            now=ist(10, 0),
            product="cake",
            customisation="Congrats",
        )

        assert diff_due.outcome.value == "IDEMPOTENCY_MISMATCH"
        assert diff_product.outcome.value == "IDEMPOTENCY_MISMATCH"
        assert diff_custom.outcome.value == "IDEMPOTENCY_MISMATCH"


class TestOrdersLambdaHandler:
    def _event(
        self,
        body: dict[str, Any],
        *,
        passcode: str | None = "secret-123",
        idem_key: str | None = "key-1",
    ) -> dict[str, Any]:
        headers: dict[str, str] = {}
        if passcode is not None:
            headers["X-Demo-Passcode"] = passcode
        if idem_key is not None:
            headers["Idempotency-Key"] = idem_key
        return {"headers": headers, "body": json.dumps(body)}

    def test_rejects_missing_or_wrong_passcode(self, ddb_client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TABLE_NAME", TABLE_NAME)
        monkeypatch.setenv("DEMO_PASSCODE", "secret-123")

        bad = lambda_handler(
            self._event({"product": "cake", "due": ist(18, 0).isoformat()}, passcode="wrong"),
            client=ddb_client,
        )
        assert bad["statusCode"] == 401

        missing = lambda_handler(
            self._event({"product": "cake", "due": ist(18, 0).isoformat()}, passcode=None),
            client=ddb_client,
        )
        assert missing["statusCode"] == 401

    def test_post_orders_201_idempotent_replay_and_409_conflict(
        self, ddb_client: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TABLE_NAME", TABLE_NAME)
        monkeypatch.setenv("DEMO_PASSCODE", "secret-123")

        payload = {
            "product": "chocolate cake",
            "due": ist(18, 0).isoformat(),
        }
        clock = lambda: ist(10, 0)

        created = lambda_handler(self._event(payload, idem_key="idem-1"), client=ddb_client, now_fn=clock)
        assert created["statusCode"] == 201
        created_body = json.loads(created["body"])
        assert created_body["status"] == "Confirmed"
        assert created_body["idempotent_replay"] is False

        replay = lambda_handler(self._event(payload, idem_key="idem-1"), client=ddb_client, now_fn=clock)
        assert replay["statusCode"] == 201
        replay_body = json.loads(replay["body"])
        assert replay_body["order_id"] == created_body["order_id"]
        assert replay_body["idempotent_replay"] is True

        conflict = lambda_handler(self._event(payload, idem_key="idem-2"), client=ddb_client, now_fn=clock)
        assert conflict["statusCode"] == 409
        conflict_body = json.loads(conflict["body"])
        assert conflict_body["reason"] == "RIDER_BUSY"
        assert conflict_body["next_slot"]["due"] == ist(18, 30).isoformat()

    def test_past_due_returns_400(self, ddb_client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TABLE_NAME", TABLE_NAME)
        monkeypatch.setenv("DEMO_PASSCODE", "secret-123")

        res = lambda_handler(
            self._event(
                {"product": "cake", "due": ist(9, 0).isoformat()},
                idem_key="past-key",
            ),
            client=ddb_client,
            now_fn=lambda: ist(10, 0),
        )
        assert res["statusCode"] == 400
        assert json.loads(res["body"])["error"] == "PAST_DUE"

    def test_post_orders_ignores_client_now_and_uses_server_clock(
        self, ddb_client: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TABLE_NAME", TABLE_NAME)
        monkeypatch.setenv("DEMO_PASSCODE", "secret-123")

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return ist(12, 0) if tz is not None else ist(12, 0).replace(tzinfo=None)

        monkeypatch.setattr("bakeslot.orders_handler.datetime", FixedDateTime)
        # Client tries to spoof "now" as 06:00 for a due=11:00 order when server time is 12:00.
        res = lambda_handler(
            self._event(
                {
                    "product": "cake",
                    "due": ist(11, 0).isoformat(),
                    "now": ist(6, 0).isoformat(),
                },
                idem_key="spoof-now-key",
            ),
            client=ddb_client,
        )
        assert res["statusCode"] == 400
        assert json.loads(res["body"])["error"] == "PAST_DUE"

    def test_post_orders_returns_503_when_transaction_retries_exhausted(
        self, ddb_client: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TABLE_NAME", TABLE_NAME)
        monkeypatch.setenv("DEMO_PASSCODE", "secret-123")

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return ist(10, 0) if tz is not None else ist(10, 0).replace(tzinfo=None)

        monkeypatch.setattr("bakeslot.orders_handler.datetime", FixedDateTime)
        monkeypatch.setattr("bakeslot.reservations.time.sleep", lambda _s: None)

        conflict_err = ClientError(
            {"Error": {"Code": "TransactionConflictException", "Message": "Busy"}},
            "TransactWriteItems",
        )
        with patch.object(ddb_client, "transact_write_items", side_effect=conflict_err):
            res = lambda_handler(
                self._event({"product": "cake", "due": ist(18, 0).isoformat()}, idem_key="busy-503"),
                client=ddb_client,
            )

        assert res["statusCode"] == 503
        body = json.loads(res["body"])
        assert "try again" in body["message"].lower()

    def test_post_orders_same_idempotency_key_with_different_fields_returns_422(
        self, ddb_client: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TABLE_NAME", TABLE_NAME)
        monkeypatch.setenv("DEMO_PASSCODE", "secret-123")

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return ist(10, 0) if tz is not None else ist(10, 0).replace(tzinfo=None)

        monkeypatch.setattr("bakeslot.orders_handler.datetime", FixedDateTime)

        first = lambda_handler(
            self._event(
                {"product": "cake", "due": ist(18, 0).isoformat(), "customisation": "A"},
                idem_key="reuse-422",
            ),
            client=ddb_client,
        )
        assert first["statusCode"] == 201

        mismatch = lambda_handler(
            self._event(
                {"product": "chocolate cake", "due": ist(18, 0).isoformat(), "customisation": "A"},
                idem_key="reuse-422",
            ),
            client=ddb_client,
        )
        assert mismatch["statusCode"] == 422
