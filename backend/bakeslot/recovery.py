"""DynamoDB disruption planning and atomic approval using TransactWriteItems."""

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
    IST,
    SLOT_DELTA,
    OrderStatus,
    Outage,
    RecoveryOutcome,
    Resource,
    ScheduledOrder,
    SchedulePlan,
    StepDurations,
    StepName,
    TimeBlock,
    iter_slots,
    to_ist,
)
from bakeslot.reservations import (
    DEFAULT_BASE_BACKOFF_SECONDS,
    DEFAULT_MAX_RETRIES,
    is_transaction_conflict,
    serialize_plan,
)
from bakeslot.scheduler import _fixed_steps_for_order, plan_recovery

MAX_TRANSACT_ITEMS = 100


class PlanStatus(str, Enum):
    """Lifecycle status for saved recovery plans."""

    PROPOSED = "Proposed"
    APPROVED = "Approved"


class ApproveOutcome(str, Enum):
    """Outcome of approving a saved recovery plan."""

    APPROVED = "APPROVED"
    NOT_FOUND = "NOT_FOUND"
    STALE = "STALE"
    TRANSACTION_TOO_LARGE = "TRANSACTION_TOO_LARGE"


@dataclass(frozen=True)
class StoredRecoveryPlan:
    """Persisted recovery plan representation."""

    plan_id: str
    status: str
    outage: dict[str, str]
    blocked_slots: list[dict[str, str]]
    changes: list[dict[str, Any]]
    unaffected_order_ids: list[str]
    created_at: str
    approved_at: str | None = None
    can_apply: bool = True
    can_apply_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "plan_id": self.plan_id,
            "status": self.status,
            "outage": self.outage,
            "blocked_slots": self.blocked_slots,
            "changes": [
                {k: v for k, v in change.items() if k not in ("expected_version", "fixed_steps")}
                for change in self.changes
            ],
            "unaffected_order_ids": self.unaffected_order_ids,
            "created_at": self.created_at,
            "can_apply": self.can_apply,
        }
        if self.can_apply_reason is not None:
            payload["can_apply_reason"] = self.can_apply_reason
        if self.approved_at is not None:
            payload["approved_at"] = self.approved_at
        return payload


@dataclass(frozen=True)
class ApproveResult:
    """Result of attempting to approve a recovery plan."""

    outcome: ApproveOutcome
    plan: StoredRecoveryPlan | None = None
    applied_items: int = 0
    message: str = ""


def _query_all(client: Any, **kwargs: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    while True:
        resp = client.query(**kwargs)
        items.extend(resp.get("Items", []))
        last_key = resp.get("LastEvaluatedKey")
        if not last_key:
            break
        kwargs["ExclusiveStartKey"] = last_key
    return items


def _slot_pk(day: date) -> str:
    return f"DAY#{day.isoformat()}"


def _slot_sk(resource: Resource, slot_dt: datetime) -> str:
    return f"{resource.value}#{to_ist(slot_dt).strftime('%H%M')}"


def _deserialize_plan(due_iso: str, schedule_map: dict[str, dict[str, str]], cool: int = 60) -> SchedulePlan:
    def make_block(step: StepName) -> TimeBlock:
        raw = schedule_map[step.value]
        return TimeBlock(
            resource=Resource(raw["resource"]),
            start=to_ist(datetime.fromisoformat(raw["start"])),
            end=to_ist(datetime.fromisoformat(raw["end"])),
            step=step,
        )

    return SchedulePlan(
        due=to_ist(datetime.fromisoformat(due_iso)),
        prep=make_block(StepName.PREP),
        bake=make_block(StepName.BAKE),
        decorate=make_block(StepName.DECORATE),
        ride=make_block(StepName.RIDE),
        cool_minutes=cool,
    )


def _load_orders_and_outages(
    client: Any,
    table_name: str,
    days: list[date],
) -> tuple[list[ScheduledOrder], dict[str, int], list[Outage]]:
    orders: list[ScheduledOrder] = []
    versions: dict[str, int] = {}
    existing_outages: list[Outage] = []

    for day in days:
        day_pk = _slot_pk(day)
        order_items = _query_all(
            client,
            TableName=table_name,
            IndexName="GSI1",
            KeyConditionExpression="GSI1PK = :pk",
            ExpressionAttributeValues={":pk": {"S": day_pk}},
        )
        for item in order_items:
            status_val = item["status"]["S"]
            if status_val in (OrderStatus.REJECTED.value, OrderStatus.UNFULFILLABLE.value):
                continue
            order_id = item["order_id"]["S"]
            schedule_map = json.loads(item["schedule"]["S"])
            due_dt = to_ist(datetime.fromisoformat(item["due"]["S"]))
            durations = StepDurations(**json.loads(item.get("durations", {}).get("S", "{}")))
            plan = _deserialize_plan(item["due"]["S"], schedule_map, durations.cool)
            orders.append(
                ScheduledOrder(
                    order_id=order_id,
                    promised_due=due_dt,
                    plan=plan,
                    product=item["product"]["S"],
                    status=OrderStatus(status_val),
                    durations=durations,
                )
            )
            versions[order_id] = int(item["version"]["N"])

        slot_items = _query_all(
            client,
            TableName=table_name,
            KeyConditionExpression="PK = :pk",
            ExpressionAttributeValues={":pk": {"S": day_pk}},
            ConsistentRead=True,
        )
        for slot_item in slot_items:
            outage_id = slot_item.get("outage_id", {}).get("S")
            if not outage_id:
                continue
            sk = slot_item["SK"]["S"]
            if "#" not in sk:
                continue
            res_str, hhmm = sk.split("#", 1)
            slot_start = datetime(
                day.year,
                day.month,
                day.day,
                int(hhmm[:2]),
                int(hhmm[2:4]),
                tzinfo=IST,
            )
            existing_outages.append(
                Outage(
                    resource=Resource(res_str),
                    start=slot_start,
                    end=slot_start + SLOT_DELTA,
                    outage_id=outage_id,
                )
            )

    return orders, versions, existing_outages


def create_disruption_plan(
    client: Any,
    table_name: str,
    resource: Resource,
    start: datetime,
    end: datetime,
    now: datetime,
    plan_id: str | None = None,
) -> StoredRecoveryPlan:
    """Compute a recovery plan via `plan_recovery` and persist it as Proposed without changing bookings."""
    start_ist = to_ist(start)
    end_ist = to_ist(end)
    now_ist = to_ist(now)

    if end_ist <= start_ist:
        raise ValueError("Outage 'end' must be after 'start'")
    if start_ist.date() != (end_ist - timedelta(microseconds=1)).date():
        raise ValueError("Outage window must fall within a single calendar day")

    assigned_plan_id = plan_id or str(uuid.uuid4())
    outage_id = f"OUTAGE#{assigned_plan_id}"
    outage = Outage(resource=resource, start=start_ist, end=end_ist, outage_id=outage_id)

    target_day = start_ist.date()
    orders, versions, existing_outages = _load_orders_and_outages(
        client, table_name, [target_day, target_day + timedelta(days=1)]
    )
    orders_by_id = {o.order_id: o for o in orders}

    recovery = plan_recovery(
        orders=orders,
        outage=outage,
        now=now_ist,
        existing_outages=existing_outages,
    )

    serialized_blocked = [
        {"resource": res.value, "start": to_ist(slot_dt).isoformat()}
        for res, slot_dt in recovery.blocked_slots
    ]

    serialized_changes: list[dict[str, Any]] = []
    for change in recovery.changes:
        orig_order = orders_by_id[change.order_id]
        fixed_steps = sorted(step.value for step in _fixed_steps_for_order(orig_order, outage, now_ist))
        serialized_changes.append(
            {
                "order_id": change.order_id,
                "expected_version": versions[change.order_id],
                "fixed_steps": fixed_steps,
                "promised_due": to_ist(change.promised_due).isoformat(),
                "outcome": change.outcome.value,
                "old_schedule": serialize_plan(change.old_plan),
                "new_due": to_ist(change.new_plan.due).isoformat() if change.new_plan else None,
                "new_schedule": serialize_plan(change.new_plan) if change.new_plan else None,
                "reason": change.reason.value if change.reason else None,
                "draft_message": change.draft_message,
            }
        )

    outage_dict = {
        "outage_id": outage_id,
        "resource": resource.value,
        "start": start_ist.isoformat(),
        "end": end_ist.isoformat(),
    }
    created_at = now_ist.isoformat()
    unaffected_ids = list(recovery.unaffected_order_ids)

    draft_plan = StoredRecoveryPlan(
        plan_id=assigned_plan_id,
        status=PlanStatus.PROPOSED.value,
        outage=outage_dict,
        blocked_slots=serialized_blocked,
        changes=serialized_changes,
        unaffected_order_ids=unaffected_ids,
        created_at=created_at,
    )
    transact_items = _build_approval_transact_items(table_name, draft_plan, created_at)
    can_apply = len(transact_items) <= MAX_TRANSACT_ITEMS
    can_apply_reason = (
        None
        if can_apply
        else (
            f"Plan requires {len(transact_items)} transaction items, "
            f"exceeding DynamoDB's {MAX_TRANSACT_ITEMS}-item limit"
        )
    )

    plan_item: dict[str, Any] = {
        "PK": {"S": f"PLAN#{assigned_plan_id}"},
        "SK": {"S": "META"},
        "plan_id": {"S": assigned_plan_id},
        "status": {"S": PlanStatus.PROPOSED.value},
        "outage": {"S": json.dumps(outage_dict)},
        "blocked_slots": {"S": json.dumps(serialized_blocked)},
        "changes": {"S": json.dumps(serialized_changes)},
        "unaffected_order_ids": {"S": json.dumps(unaffected_ids)},
        "created_at": {"S": created_at},
        "can_apply": {"BOOL": can_apply},
    }
    if can_apply_reason is not None:
        plan_item["can_apply_reason"] = {"S": can_apply_reason}

    client.put_item(
        TableName=table_name,
        Item=plan_item,
        ConditionExpression="attribute_not_exists(PK)",
    )

    return StoredRecoveryPlan(
        plan_id=assigned_plan_id,
        status=PlanStatus.PROPOSED.value,
        outage=outage_dict,
        blocked_slots=serialized_blocked,
        changes=serialized_changes,
        unaffected_order_ids=unaffected_ids,
        created_at=created_at,
        can_apply=can_apply,
        can_apply_reason=can_apply_reason,
    )


def _plan_from_item(item: dict[str, Any]) -> StoredRecoveryPlan:
    return StoredRecoveryPlan(
        plan_id=item["plan_id"]["S"],
        status=item["status"]["S"],
        outage=json.loads(item["outage"]["S"]),
        blocked_slots=json.loads(item["blocked_slots"]["S"]),
        changes=json.loads(item["changes"]["S"]),
        unaffected_order_ids=json.loads(item["unaffected_order_ids"]["S"]),
        created_at=item["created_at"]["S"],
        approved_at=item["approved_at"]["S"] if "approved_at" in item else None,
        can_apply=item["can_apply"]["BOOL"] if "can_apply" in item else True,
        can_apply_reason=item["can_apply_reason"]["S"] if "can_apply_reason" in item else None,
    )


def _build_approval_transact_items(
    table_name: str,
    plan: StoredRecoveryPlan,
    approved_at: str,
) -> list[dict[str, Any]]:
    transact_items: list[dict[str, Any]] = [
        {
            "Update": {
                "TableName": table_name,
                "Key": {"PK": {"S": f"PLAN#{plan.plan_id}"}, "SK": {"S": "META"}},
                "UpdateExpression": "SET #s = :approved, approved_at = :ts",
                "ConditionExpression": "#s = :proposed",
                "ExpressionAttributeNames": {"#s": "status"},
                "ExpressionAttributeValues": {
                    ":proposed": {"S": PlanStatus.PROPOSED.value},
                    ":approved": {"S": PlanStatus.APPROVED.value},
                    ":ts": {"S": approved_at},
                },
            }
        }
    ]

    old_slots: dict[tuple[Resource, datetime], str] = {}
    new_slots: dict[tuple[Resource, datetime], tuple[str, str, str]] = {}

    for change in plan.changes:
        order_id = change["order_id"]
        expected_version = int(change["expected_version"])
        next_version = expected_version + 1
        fixed_steps = set(change.get("fixed_steps", ()))

        if change["outcome"] == RecoveryOutcome.UNFULFILLABLE.value or change["new_schedule"] is None:
            transact_items.append(
                {
                    "Update": {
                        "TableName": table_name,
                        "Key": {"PK": {"S": f"ORDER#{order_id}"}, "SK": {"S": "META"}},
                        "UpdateExpression": "SET #s = :status, version = :next_v",
                        "ConditionExpression": "version = :expected_v",
                        "ExpressionAttributeNames": {"#s": "status"},
                        "ExpressionAttributeValues": {
                            ":status": {"S": OrderStatus.UNFULFILLABLE.value},
                            ":expected_v": {"N": str(expected_version)},
                            ":next_v": {"N": str(next_version)},
                        },
                    }
                }
            )
        else:
            new_due_iso = change["new_due"]
            new_day_pk = _slot_pk(to_ist(datetime.fromisoformat(new_due_iso)).date())
            transact_items.append(
                {
                    "Update": {
                        "TableName": table_name,
                        "Key": {"PK": {"S": f"ORDER#{order_id}"}, "SK": {"S": "META"}},
                        "UpdateExpression": (
                            "SET #s = :status, version = :next_v, due = :due, "
                            "schedule = :sched, GSI1PK = :gsi1pk, recovered = :recovered"
                        ),
                        "ConditionExpression": "version = :expected_v",
                        "ExpressionAttributeNames": {"#s": "status"},
                        "ExpressionAttributeValues": {
                            ":status": {"S": OrderStatus.CONFIRMED.value},
                            ":expected_v": {"N": str(expected_version)},
                            ":next_v": {"N": str(next_version)},
                            ":due": {"S": new_due_iso},
                            ":sched": {"S": json.dumps(change["new_schedule"])},
                            ":gsi1pk": {"S": new_day_pk},
                            ":recovered": {"BOOL": True},
                        },
                    }
                }
            )

        for step_name, block in change["old_schedule"].items():
            if step_name in fixed_steps:
                continue
            res = Resource(block["resource"])
            for slot_dt in iter_slots(
                datetime.fromisoformat(block["start"]),
                datetime.fromisoformat(block["end"]),
            ):
                old_slots[(res, slot_dt)] = order_id

        if change["new_schedule"] is not None:
            for step_name, block in change["new_schedule"].items():
                if step_name in fixed_steps:
                    continue
                res = Resource(block["resource"])
                for slot_dt in iter_slots(
                    datetime.fromisoformat(block["start"]),
                    datetime.fromisoformat(block["end"]),
                ):
                    new_slots[(res, slot_dt)] = (order_id, step_name, "order")

    outage_id = plan.outage["outage_id"]
    for blocked in plan.blocked_slots:
        res = Resource(blocked["resource"])
        slot_dt = to_ist(datetime.fromisoformat(blocked["start"]))
        new_slots[(res, slot_dt)] = (outage_id, "outage", "outage")

    for key in sorted(old_slots.keys() | new_slots.keys(), key=lambda item: (item[0].value, item[1])):
        res, slot_dt = key
        slot_key = {"PK": {"S": _slot_pk(slot_dt.date())}, "SK": {"S": _slot_sk(res, slot_dt)}}
        in_old = key in old_slots
        in_new = key in new_slots

        if in_old and in_new:
            old_owner = old_slots[key]
            new_owner, new_step, kind = new_slots[key]
            if kind == "order" and old_owner == new_owner:
                # Same order keeps this slot; no slot write needed.
                continue
            # Reused slot (or outage overwriting a freed order slot): single conditional overwrite.
            item = dict(slot_key)
            if kind == "outage":
                item["outage_id"] = {"S": new_owner}
                item["step"] = {"S": "outage"}
            else:
                item["order_id"] = {"S": new_owner}
                item["step"] = {"S": new_step}
            transact_items.append(
                {
                    "Put": {
                        "TableName": table_name,
                        "Item": item,
                        "ConditionExpression": "order_id = :prev_owner",
                        "ExpressionAttributeValues": {":prev_owner": {"S": old_owner}},
                    }
                }
            )
        elif in_new:
            new_owner, new_step, kind = new_slots[key]
            item = dict(slot_key)
            if kind == "outage":
                item["outage_id"] = {"S": new_owner}
                item["step"] = {"S": "outage"}
            else:
                item["order_id"] = {"S": new_owner}
                item["step"] = {"S": new_step}
            transact_items.append(
                {
                    "Put": {
                        "TableName": table_name,
                        "Item": item,
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                }
            )
        else:
            old_owner = old_slots[key]
            transact_items.append(
                {
                    "Delete": {
                        "TableName": table_name,
                        "Key": slot_key,
                        "ConditionExpression": "order_id = :prev_owner",
                        "ExpressionAttributeValues": {":prev_owner": {"S": old_owner}},
                    }
                }
            )

    return transact_items


def _is_time_stale(plan: StoredRecoveryPlan, now_ist: datetime) -> str | None:
    """Return a staleness reason if any moved or unfulfillable non-fixed step has elapsed."""
    created_at_ist = to_ist(datetime.fromisoformat(plan.created_at))
    for change in plan.changes:
        fixed_steps = set(change.get("fixed_steps", ()))
        old_sched = change["old_schedule"]
        new_sched = change.get("new_schedule")
        for step_name, old_block in old_sched.items():
            if step_name in fixed_steps:
                continue
            old_start = to_ist(datetime.fromisoformat(old_block["start"]))
            if new_sched is not None:
                new_block = new_sched[step_name]
                new_start = to_ist(datetime.fromisoformat(new_block["start"]))
                if (
                    new_block["resource"] == old_block["resource"]
                    and new_start == old_start
                    and to_ist(datetime.fromisoformat(new_block["end"]))
                    == to_ist(datetime.fromisoformat(old_block["end"]))
                ):
                    # Unchanged steps do not trigger staleness.
                    continue
                if new_start < now_ist:
                    return (
                        f"Moved step {change['order_id']}.{step_name} start "
                        f"{new_start.isoformat()} is earlier than now"
                    )

            if created_at_ist <= old_start < now_ist:
                return (
                    f"Step {change['order_id']}.{step_name} start "
                    f"{old_start.isoformat()} passed after proposal"
                )
    return None


def approve_disruption_plan(
    client: Any,
    table_name: str,
    plan_id: str,
    now: datetime,
    max_retries: int = DEFAULT_MAX_RETRIES,
    base_backoff_seconds: float = DEFAULT_BASE_BACKOFF_SECONDS,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> ApproveResult:
    """Atomically apply a Proposed recovery plan via TransactWriteItems."""
    resp = client.get_item(
        TableName=table_name,
        Key={"PK": {"S": f"PLAN#{plan_id}"}, "SK": {"S": "META"}},
        ConsistentRead=True,
    )
    item = resp.get("Item")
    if not item:
        return ApproveResult(outcome=ApproveOutcome.NOT_FOUND, message=f"Plan {plan_id} not found")

    plan = _plan_from_item(item)
    if plan.status != PlanStatus.PROPOSED.value:
        return ApproveResult(
            outcome=ApproveOutcome.STALE,
            plan=plan,
            message="Recovery plan is no longer in Proposed status",
        )

    now_ist = to_ist(now)
    stale_reason = _is_time_stale(plan, now_ist)
    if stale_reason is not None:
        return ApproveResult(
            outcome=ApproveOutcome.STALE,
            plan=plan,
            message=stale_reason,
        )

    approved_at = now_ist.isoformat()
    transact_items = _build_approval_transact_items(table_name, plan, approved_at)
    if len(transact_items) > MAX_TRANSACT_ITEMS:
        return ApproveResult(
            outcome=ApproveOutcome.TRANSACTION_TOO_LARGE,
            plan=plan,
            applied_items=len(transact_items),
            message=(
                f"Plan requires {len(transact_items)} transaction items, "
                f"exceeding DynamoDB's {MAX_TRANSACT_ITEMS}-item limit"
            ),
        )

    for attempt in range(max_retries + 1):
        try:
            client.transact_write_items(TransactItems=transact_items)
            approved_plan = StoredRecoveryPlan(
                plan_id=plan.plan_id,
                status=PlanStatus.APPROVED.value,
                outage=plan.outage,
                blocked_slots=plan.blocked_slots,
                changes=plan.changes,
                unaffected_order_ids=plan.unaffected_order_ids,
                created_at=plan.created_at,
                approved_at=approved_at,
                can_apply=plan.can_apply,
                can_apply_reason=plan.can_apply_reason,
            )
            return ApproveResult(
                outcome=ApproveOutcome.APPROVED,
                plan=approved_plan,
                applied_items=len(transact_items),
            )
        except ClientError as err:
            if is_transaction_conflict(err):
                if attempt < max_retries:
                    delay = base_backoff_seconds * (2**attempt) + random.uniform(0, base_backoff_seconds)
                    sleep_fn(delay)
                    continue
                raise

            if err.response.get("Error", {}).get("Code") == "TransactionCanceledException":
                return ApproveResult(
                    outcome=ApproveOutcome.STALE,
                    plan=plan,
                    message="Schedule or plan changed since proposal; nothing applied",
                )
            raise

    raise RuntimeError("Unreachable transaction retry termination")
