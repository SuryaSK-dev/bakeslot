"""DynamoDB atomic reservation module using TransactWriteItems."""

from __future__ import annotations

import json
import random
import time
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum
from typing import Any, Callable

from botocore.exceptions import ClientError

from bakeslot.models import (
    DEFAULT_DURATIONS,
    IST,
    FailureReason,
    OrderRequest,
    OrderStatus,
    Resource,
    SchedulePlan,
    SlotCalendar,
    StepDurations,
    round_down_15,
    to_ist,
)
from bakeslot.scheduler import next_slot, schedule

DEFAULT_MAX_RETRIES = 4
DEFAULT_MAX_REPLAN_ATTEMPTS = 3
DEFAULT_BASE_BACKOFF_SECONDS = 0.05
TRANSIENT_CONFLICT_CODES = frozenset(
    {
        "TransactionConflictException",
        "ProvisionedThroughputExceededException",
        "ThrottlingException",
    }
)


class ReservationOutcome(str, Enum):
    """Result category for a reservation attempt."""

    RESERVED = "RESERVED"
    CONFLICT = "CONFLICT"
    REJECTED = "REJECTED"
    IDEMPOTENCY_MISMATCH = "IDEMPOTENCY_MISMATCH"


@dataclass(frozen=True)
class StoredOrder:
    """Order record stored in and retrieved from DynamoDB."""

    order_id: str
    product: str
    status: str
    due: datetime
    schedule: dict[str, dict[str, str]]
    version: int
    customisation: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "order_id": self.order_id,
            "product": self.product,
            "status": self.status,
            "due": self.due.isoformat(),
            "schedule": self.schedule,
            "version": self.version,
        }
        if self.customisation is not None:
            payload["customisation"] = self.customisation
        return payload


@dataclass(frozen=True)
class ReservationResult:
    """Outcome of attempting to reserve an order in DynamoDB."""

    outcome: ReservationOutcome
    order: StoredOrder | None = None
    idempotent_replay: bool = False
    reason: FailureReason | None = None
    alternative_plan: SchedulePlan | None = None


def serialize_plan(plan: SchedulePlan) -> dict[str, dict[str, str]]:
    """Serialize a SchedulePlan into ISO-8601 IST step windows."""
    return {
        block.step.value: {
            "resource": block.resource.value,
            "start": to_ist(block.start).isoformat(),
            "end": to_ist(block.end).isoformat(),
        }
        for block in plan.blocks()
    }


def _slot_pk(day: date) -> str:
    return f"DAY#{day.isoformat()}"


def _slot_sk(resource: Resource, slot_dt: datetime) -> str:
    return f"{resource.value}#{to_ist(slot_dt).strftime('%H%M')}"


def _parse_slot_sk(day: date, sk: str) -> tuple[Resource, datetime] | None:
    if "#" not in sk:
        return None
    res_str, hhmm = sk.split("#", 1)
    try:
        resource = Resource(res_str)
        hour = int(hhmm[:2])
        minute = int(hhmm[2:4])
        return resource, datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST)
    except (ValueError, IndexError):
        return None


def _stored_order_from_item(item: dict[str, Any]) -> StoredOrder:
    return StoredOrder(
        order_id=item["order_id"]["S"],
        product=item["product"]["S"],
        status=item["status"]["S"],
        due=to_ist(datetime.fromisoformat(item["due"]["S"])),
        schedule=json.loads(item["schedule"]["S"]),
        version=int(item["version"]["N"]),
        customisation=item["customisation"]["S"] if "customisation" in item else None,
    )


def _get_order_by_id(client: Any, table_name: str, order_id: str) -> StoredOrder | None:
    resp = client.get_item(
        TableName=table_name,
        Key={"PK": {"S": f"ORDER#{order_id}"}, "SK": {"S": "META"}},
        ConsistentRead=True,
    )
    item = resp.get("Item")
    return _stored_order_from_item(item) if item else None


def _get_idempotency_item(client: Any, table_name: str, idempotency_key: str) -> dict[str, Any] | None:
    resp = client.get_item(
        TableName=table_name,
        Key={"PK": {"S": f"IDEM#{idempotency_key}"}, "SK": {"S": "META"}},
        ConsistentRead=True,
    )
    return resp.get("Item")


def _resolve_idempotent_request(
    client: Any,
    table_name: str,
    idempotency_key: str,
    due_ist: datetime,
    product: str,
    customisation: str | None,
) -> ReservationResult | None:
    idem_item = _get_idempotency_item(client, table_name, idempotency_key)
    if idem_item is None:
        return None

    existing_order = _get_order_by_id(client, table_name, idem_item["order_id"]["S"])
    if existing_order is None:
        return None

    stored_product = idem_item.get("product", {}).get("S", existing_order.product)
    stored_customisation = (
        idem_item["customisation"]["S"]
        if "customisation" in idem_item
        else existing_order.customisation
    )
    if "requested_due" in idem_item:
        same_due = to_ist(datetime.fromisoformat(idem_item["requested_due"]["S"])) == due_ist
    else:
        same_due = existing_order.due == round_down_15(due_ist)

    if not same_due or stored_product != product or stored_customisation != customisation:
        return ReservationResult(outcome=ReservationOutcome.IDEMPOTENCY_MISMATCH)

    return ReservationResult(
        outcome=ReservationOutcome.RESERVED,
        order=existing_order,
        idempotent_replay=True,
    )


def load_calendar_for_days(client: Any, table_name: str, days: list[date]) -> SlotCalendar:
    """Query DynamoDB for all reserved/blocked slots on the requested dates."""
    calendar = SlotCalendar()
    for day in days:
        kwargs: dict[str, Any] = {
            "TableName": table_name,
            "KeyConditionExpression": "PK = :pk",
            "ExpressionAttributeValues": {":pk": {"S": _slot_pk(day)}},
            "ConsistentRead": True,
        }
        while True:
            resp = client.query(**kwargs)
            for item in resp.get("Items", []):
                parsed = _parse_slot_sk(day, item["SK"]["S"])
                if parsed is None:
                    continue
                resource, slot_dt = parsed
                owner = (
                    item.get("order_id", {}).get("S")
                    or item.get("outage_id", {}).get("S")
                    or "OCCUPIED"
                )
                calendar.occupied[(resource, slot_dt)] = owner
            last_key = resp.get("LastEvaluatedKey")
            if not last_key:
                break
            kwargs["ExclusiveStartKey"] = last_key
    return calendar


def _build_transact_items(
    table_name: str,
    order_id: str,
    idempotency_key: str,
    product: str,
    customisation: str | None,
    requested_due: datetime,
    plan: SchedulePlan,
    now_ist: datetime,
) -> list[dict[str, Any]]:
    schedule_dict = serialize_plan(plan)
    order_item: dict[str, Any] = {
        "PK": {"S": f"ORDER#{order_id}"},
        "SK": {"S": "META"},
        "GSI1PK": {"S": _slot_pk(plan.due.date())},
        "GSI1SK": {"S": f"ORDER#{order_id}"},
        "order_id": {"S": order_id},
        "product": {"S": product},
        "status": {"S": OrderStatus.CONFIRMED.value},
        "due": {"S": plan.due.isoformat()},
        "schedule": {"S": json.dumps(schedule_dict)},
        "version": {"N": "1"},
        "created_at": {"S": now_ist.isoformat()},
    }
    if customisation is not None:
        order_item["customisation"] = {"S": customisation}

    idem_item: dict[str, Any] = {
        "PK": {"S": f"IDEM#{idempotency_key}"},
        "SK": {"S": "META"},
        "order_id": {"S": order_id},
        "product": {"S": product},
        "requested_due": {"S": requested_due.isoformat()},
        "created_at": {"S": now_ist.isoformat()},
    }
    if customisation is not None:
        idem_item["customisation"] = {"S": customisation}

    transact_items: list[dict[str, Any]] = [
        {
            "Put": {
                "TableName": table_name,
                "Item": order_item,
                "ConditionExpression": "attribute_not_exists(PK)",
            }
        },
        {
            "Put": {
                "TableName": table_name,
                "Item": idem_item,
                "ConditionExpression": "attribute_not_exists(PK)",
            }
        },
    ]

    for block in plan.blocks():
        for slot_dt in block.slots():
            transact_items.append(
                {
                    "Put": {
                        "TableName": table_name,
                        "Item": {
                            "PK": {"S": _slot_pk(slot_dt.date())},
                            "SK": {"S": _slot_sk(block.resource, slot_dt)},
                            "order_id": {"S": order_id},
                            "step": {"S": block.step.value},
                        },
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                }
            )

    return transact_items


def is_transaction_conflict(err: ClientError) -> bool:
    """Return True if `err` is a transient DynamoDB transaction conflict or throttling error."""
    code = err.response.get("Error", {}).get("Code", "")
    if code in TRANSIENT_CONFLICT_CODES:
        return True
    if code == "TransactionCanceledException":
        reasons = err.response.get("CancellationReasons", [])
        return any(r.get("Code") == "TransactionConflict" for r in reasons)
    return False


def reserve_order(
    client: Any,
    table_name: str,
    idempotency_key: str,
    due: datetime,
    now: datetime,
    product: str = "cake",
    customisation: str | None = None,
    order_id: str | None = None,
    durations: StepDurations = DEFAULT_DURATIONS,
    max_retries: int = DEFAULT_MAX_RETRIES,
    max_replan_attempts: int = DEFAULT_MAX_REPLAN_ATTEMPTS,
    base_backoff_seconds: float = DEFAULT_BASE_BACKOFF_SECONDS,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> ReservationResult:
    """Schedule and atomically reserve an order in DynamoDB via TransactWriteItems."""
    if not idempotency_key or not idempotency_key.strip():
        raise ValueError("idempotency_key is required")

    now_ist = to_ist(now)
    due_ist = to_ist(due)

    existing_res = _resolve_idempotent_request(
        client=client,
        table_name=table_name,
        idempotency_key=idempotency_key,
        due_ist=due_ist,
        product=product,
        customisation=customisation,
    )
    if existing_res is not None:
        return existing_res

    assigned_order_id = order_id or str(uuid.uuid4())
    req = OrderRequest(order_id=assigned_order_id, product=product, durations=durations)
    target_day = round_down_15(due_ist).date()

    calendar = load_calendar_for_days(client, table_name, [target_day])
    sched_res = schedule(req, due=due_ist, now=now_ist, calendar=calendar)

    if not sched_res.feasible or sched_res.plan is None:
        reason = sched_res.reason
        if reason in (FailureReason.PAST_DUE, FailureReason.OUTSIDE_HOURS):
            return ReservationResult(outcome=ReservationOutcome.REJECTED, reason=reason)
        full_calendar = load_calendar_for_days(
            client, table_name, [target_day, target_day + timedelta(days=1)]
        )
        alt_plan = next_slot(req, due=due_ist, now=now_ist, calendar=full_calendar)
        return ReservationResult(
            outcome=ReservationOutcome.CONFLICT,
            reason=reason,
            alternative_plan=alt_plan,
        )

    plan = sched_res.plan
    transact_items = _build_transact_items(
        table_name=table_name,
        order_id=assigned_order_id,
        idempotency_key=idempotency_key,
        product=product,
        customisation=customisation,
        requested_due=due_ist,
        plan=plan,
        now_ist=now_ist,
    )

    conflict_attempts = 0
    replan_attempts = 0

    while True:
        try:
            client.transact_write_items(TransactItems=transact_items)
            stored = StoredOrder(
                order_id=assigned_order_id,
                product=product,
                status=OrderStatus.CONFIRMED.value,
                due=plan.due,
                schedule=serialize_plan(plan),
                version=1,
                customisation=customisation,
            )
            return ReservationResult(
                outcome=ReservationOutcome.RESERVED,
                order=stored,
                idempotent_replay=False,
            )
        except ClientError as err:
            if is_transaction_conflict(err):
                if conflict_attempts < max_retries:
                    delay = base_backoff_seconds * (2**conflict_attempts) + random.uniform(
                        0, base_backoff_seconds
                    )
                    conflict_attempts += 1
                    sleep_fn(delay)
                    continue
                raise

            if err.response.get("Error", {}).get("Code") == "TransactionCanceledException":
                reasons = err.response.get("CancellationReasons", [])
                # Check if the idempotency item (index 1) lost a concurrent race.
                if len(reasons) > 1 and reasons[1].get("Code") == "ConditionalCheckFailed":
                    replayed_res = _resolve_idempotent_request(
                        client=client,
                        table_name=table_name,
                        idempotency_key=idempotency_key,
                        due_ist=due_ist,
                        product=product,
                        customisation=customisation,
                    )
                    if replayed_res is not None:
                        return replayed_res

                # Otherwise a slot conflicted; reload state and check if same due is still feasible.
                fresh_calendar = load_calendar_for_days(
                    client, table_name, [target_day, target_day + timedelta(days=1)]
                )
                recheck = schedule(req, due=due_ist, now=now_ist, calendar=fresh_calendar)
                if recheck.feasible and recheck.plan is not None:
                    if replan_attempts < max_replan_attempts:
                        replan_attempts += 1
                        plan = recheck.plan
                        transact_items = _build_transact_items(
                            table_name=table_name,
                            order_id=assigned_order_id,
                            idempotency_key=idempotency_key,
                            product=product,
                            customisation=customisation,
                            requested_due=due_ist,
                            plan=plan,
                            now_ist=now_ist,
                        )
                        continue
                    return ReservationResult(
                        outcome=ReservationOutcome.CONFLICT,
                        reason=FailureReason.RIDER_BUSY,
                        alternative_plan=recheck.plan,
                    )

                alt_plan = next_slot(req, due=due_ist, now=now_ist, calendar=fresh_calendar)
                return ReservationResult(
                    outcome=ReservationOutcome.CONFLICT,
                    reason=recheck.reason,
                    alternative_plan=alt_plan,
                )

            raise
