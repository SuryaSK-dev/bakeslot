"""Pure-Python scheduling and outage recovery logic for BakeSlot."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from bakeslot.models import (
    MAX_DECORATE_TO_RIDE_GAP_MINUTES,
    SLOT_DELTA,
    FailureReason,
    OrderRecoveryChange,
    OrderRequest,
    OrderStatus,
    Outage,
    RecoveryOutcome,
    RecoveryPlan,
    Resource,
    ScheduledOrder,
    SchedulePlan,
    ScheduleResult,
    SlotCalendar,
    StepDurations,
    StepName,
    TimeBlock,
    round_down_15,
    round_up_15,
    to_ist,
    working_window,
)


def _find_latest_free_block(
    calendar: SlotCalendar,
    resource: Resource,
    step: StepName,
    duration_minutes: int,
    earliest_start: datetime,
    latest_end: datetime,
) -> TimeBlock | None:
    """Find the latest contiguous free block of `duration_minutes` within [earliest_start, latest_end]."""
    duration = timedelta(minutes=duration_minutes)
    delivery_day = latest_end.date()
    open_dt, close_dt = working_window(resource, delivery_day)
    min_start = max(earliest_start, open_dt)
    end_cursor = min(round_down_15(latest_end), close_dt)

    while end_cursor - duration >= min_start:
        start_cursor = end_cursor - duration
        if calendar.is_block_free(resource, start_cursor, end_cursor):
            return TimeBlock(
                resource=resource,
                start=start_cursor,
                end=end_cursor,
                step=step,
            )
        end_cursor -= SLOT_DELTA
    return None


def _schedule_with_fixed(
    order: OrderRequest,
    due: datetime,
    now: datetime,
    calendar: SlotCalendar,
    fixed: dict[StepName, TimeBlock] | None = None,
) -> ScheduleResult:
    """Attempt to schedule `order` for exact `due` while preserving any `fixed` steps."""
    fixed_steps = fixed or {}
    durations: StepDurations = order.durations
    now_rounded = round_up_15(now)
    due_rounded = round_down_15(due)

    if due_rounded <= now_rounded:
        return ScheduleResult(feasible=False, reason=FailureReason.PAST_DUE)

    delivery_day = due_rounded.date()
    for fixed_block in fixed_steps.values():
        if fixed_block.start.date() != delivery_day:
            return ScheduleResult(feasible=False, reason=FailureReason.OUTSIDE_HOURS)

    ride_delta = timedelta(minutes=durations.ride)
    decorate_delta = timedelta(minutes=durations.decorate)
    cool_delta = timedelta(minutes=durations.cool)
    bake_delta = timedelta(minutes=durations.bake)
    prep_delta = timedelta(minutes=durations.prep)

    ride_start = due_rounded - ride_delta
    rider_open, rider_close = working_window(Resource.RIDER, delivery_day)
    baker_open, _ = working_window(Resource.BAKER, delivery_day)
    oven_open, _ = working_window(Resource.OVEN, delivery_day)

    total_min_span = prep_delta + bake_delta + cool_delta + decorate_delta + ride_delta
    earliest_kitchen_open = min(baker_open, oven_open)

    if (
        ride_start.date() != delivery_day
        or ride_start < rider_open
        or due_rounded > rider_close
        or due_rounded - total_min_span < earliest_kitchen_open
    ):
        return ScheduleResult(feasible=False, reason=FailureReason.OUTSIDE_HOURS)

    # 1. Ride
    if StepName.RIDE in fixed_steps:
        ride_block = fixed_steps[StepName.RIDE]
        if ride_block.end != due_rounded:
            return ScheduleResult(feasible=False, reason=FailureReason.RIDER_BUSY)
    else:
        if not calendar.is_block_free(Resource.RIDER, ride_start, due_rounded):
            return ScheduleResult(feasible=False, reason=FailureReason.RIDER_BUSY)
        ride_block = TimeBlock(
            resource=Resource.RIDER,
            start=ride_start,
            end=due_rounded,
            step=StepName.RIDE,
        )

    # 2. Decorate (must end <= ride.start and >= ride.start - 120 minutes)
    max_gap = timedelta(minutes=MAX_DECORATE_TO_RIDE_GAP_MINUTES)
    if StepName.DECORATE in fixed_steps:
        decorate_block = fixed_steps[StepName.DECORATE]
        if decorate_block.end > ride_block.start:
            return ScheduleResult(feasible=False, reason=FailureReason.TOO_SOON)
        if ride_block.start - decorate_block.end > max_gap:
            return ScheduleResult(feasible=False, reason=FailureReason.DECORATE_BUSY)
    else:
        earliest_decorate_start = max(
            baker_open,
            ride_block.start - max_gap - decorate_delta,
            fixed_steps[StepName.BAKE].end + cool_delta if StepName.BAKE in fixed_steps else baker_open,
        )
        decorate_block = _find_latest_free_block(
            calendar=calendar,
            resource=Resource.BAKER,
            step=StepName.DECORATE,
            duration_minutes=durations.decorate,
            earliest_start=earliest_decorate_start,
            latest_end=ride_block.start,
        )
        if decorate_block is None:
            return ScheduleResult(feasible=False, reason=FailureReason.DECORATE_BUSY)

    # 3. Bake (must end <= decorate.start - cool)
    if StepName.BAKE in fixed_steps:
        bake_block = fixed_steps[StepName.BAKE]
        if bake_block.end > decorate_block.start - cool_delta:
            return ScheduleResult(feasible=False, reason=FailureReason.OVEN_BUSY)
    else:
        earliest_bake_start = max(
            oven_open,
            fixed_steps[StepName.PREP].end if StepName.PREP in fixed_steps else oven_open,
        )
        bake_block = _find_latest_free_block(
            calendar=calendar,
            resource=Resource.OVEN,
            step=StepName.BAKE,
            duration_minutes=durations.bake,
            earliest_start=earliest_bake_start,
            latest_end=decorate_block.start - cool_delta,
        )
        if bake_block is None:
            return ScheduleResult(feasible=False, reason=FailureReason.OVEN_BUSY)

    # 4. Prep (must end <= bake.start)
    if StepName.PREP in fixed_steps:
        prep_block = fixed_steps[StepName.PREP]
        if prep_block.end > bake_block.start:
            return ScheduleResult(feasible=False, reason=FailureReason.PREP_BUSY)
    else:
        prep_block = _find_latest_free_block(
            calendar=calendar,
            resource=Resource.BAKER,
            step=StepName.PREP,
            duration_minutes=durations.prep,
            earliest_start=baker_open,
            latest_end=bake_block.start,
        )
        if prep_block is None:
            return ScheduleResult(feasible=False, reason=FailureReason.PREP_BUSY)

    # 5. All newly scheduled steps must start at or after rounded `now`
    new_blocks = [b for b in (prep_block, bake_block, decorate_block, ride_block) if b.step not in fixed_steps]
    if any(b.start < now_rounded for b in new_blocks):
        return ScheduleResult(feasible=False, reason=FailureReason.TOO_SOON)

    return ScheduleResult(
        feasible=True,
        plan=SchedulePlan(
            due=due_rounded,
            prep=prep_block,
            bake=bake_block,
            decorate=decorate_block,
            ride=ride_block,
            cool_minutes=durations.cool,
        ),
    )


def schedule(
    order: OrderRequest,
    due: datetime,
    now: datetime,
    calendar: SlotCalendar,
) -> ScheduleResult:
    """Try to schedule `order` for `due` at current time `now` using `calendar`."""
    return _schedule_with_fixed(order=order, due=due, now=now, calendar=calendar)


def _search_next_slot(
    order: OrderRequest,
    after_due: datetime,
    now: datetime,
    calendar: SlotCalendar,
    fixed: dict[StepName, TimeBlock] | None = None,
    allow_next_day: bool = True,
) -> SchedulePlan | None:
    """Search later 15-minute due times on the same day, then optionally the next day."""
    now_rounded = round_up_15(now)
    due_rounded = round_down_15(after_due)
    start_day = due_rounded.date()
    days_to_search: tuple[date, ...] = (
        (start_day, start_day + timedelta(days=1)) if allow_next_day else (start_day,)
    )

    for day_idx, target_day in enumerate(days_to_search):
        rider_open, rider_close = working_window(Resource.RIDER, target_day)
        earliest_possible_due = rider_open + timedelta(minutes=order.durations.ride)
        if day_idx == 0:
            candidate = max(due_rounded + SLOT_DELTA, earliest_possible_due, now_rounded + SLOT_DELTA)
        else:
            candidate = max(earliest_possible_due, now_rounded + SLOT_DELTA)

        while candidate <= rider_close:
            res = _schedule_with_fixed(
                order=order,
                due=candidate,
                now=now,
                calendar=calendar,
                fixed=fixed,
            )
            if res.feasible and res.plan is not None:
                return res.plan
            candidate += SLOT_DELTA

    return None


def next_slot(
    order: OrderRequest,
    due: datetime,
    now: datetime,
    calendar: SlotCalendar,
) -> SchedulePlan | None:
    """Find the first feasible schedule after `due`, searching later that day then the next day."""
    return _search_next_slot(
        order=order,
        after_due=due,
        now=now,
        calendar=calendar,
        fixed=None,
        allow_next_day=True,
    )


def _overlaps(block: TimeBlock, start: datetime, end: datetime) -> bool:
    return block.start < end and block.end > start


def _fixed_steps_for_order(
    order: ScheduledOrder,
    outage: Outage,
    now_ist: datetime,
) -> dict[StepName, TimeBlock]:
    """Determine which steps of an affected order remain fixed during recovery."""
    outage_start = to_ist(outage.start)
    outage_end = to_ist(outage.end)

    fixed: dict[StepName, TimeBlock] = {}
    for block in order.plan.blocks():
        is_finished = block.end <= now_ist
        is_in_progress = block.start < now_ist < block.end
        if is_in_progress and block.resource == outage.resource and _overlaps(block, outage_start, outage_end):
            # An in-progress step hit by an outage on its own resource must be rescheduled.
            continue
        if is_finished or is_in_progress:
            fixed[block.step] = block

    # Exception: if an outage hits a bake in progress, redo prep and bake.
    bake = order.plan.bake
    bake_in_progress = bake.start < now_ist < bake.end
    if (
        outage.resource == Resource.OVEN
        and bake_in_progress
        and _overlaps(bake, outage_start, outage_end)
    ):
        fixed.pop(StepName.PREP, None)
        fixed.pop(StepName.BAKE, None)

    return fixed


def _format_time(dt: datetime) -> str:
    return to_ist(dt).strftime("%Y-%m-%d %H:%M IST")


def _draft_message(
    order: ScheduledOrder,
    outage: Outage,
    outcome: RecoveryOutcome,
    new_plan: SchedulePlan | None,
) -> str:
    old_due = _format_time(order.promised_due)
    resource_name = outage.resource.value.lower()
    if outcome == RecoveryOutcome.KEPT_PROMISE:
        return f"Order {order.order_id}: still on schedule for {old_due}."
    if outcome == RecoveryOutcome.RESCHEDULED and new_plan is not None:
        new_due = _format_time(new_plan.due)
        return (
            f"Order {order.order_id}: due to a {resource_name} outage, "
            f"delivery moved from {old_due} to {new_due}."
        )
    return (
        f"Order {order.order_id}: unable to fulfill for {old_due} due to a "
        f"{resource_name} outage; no recovery slot available."
    )


def plan_recovery(
    orders: list[ScheduledOrder],
    outage: Outage,
    now: datetime,
    existing_outages: list[Outage] | None = None,
) -> RecoveryPlan:
    """Build an earliest-deadline-first recovery plan for a resource outage."""
    now_ist = to_ist(now)
    outage_start = to_ist(outage.start)
    outage_end = to_ist(outage.end)

    calendar = SlotCalendar.from_orders(orders, existing_outages)
    blocked_slots: list[tuple[Resource, datetime]] = calendar.block_outage(outage)

    affected: list[ScheduledOrder] = []
    unaffected_ids: list[str] = []

    for order in orders:
        if order.status not in (OrderStatus.CONFIRMED, OrderStatus.AT_RISK):
            unaffected_ids.append(order.order_id)
            continue

        hit_by_outage = any(
            block.resource == outage.resource
            and _overlaps(block, outage_start, outage_end)
            and block.end > now_ist
            for block in order.plan.blocks()
        )
        if hit_by_outage:
            affected.append(order)
        else:
            unaffected_ids.append(order.order_id)

    fixed_by_order: dict[str, dict[StepName, TimeBlock]] = {}
    for order in affected:
        fixed = _fixed_steps_for_order(order, outage, now_ist)
        fixed_by_order[order.order_id] = fixed
        # Free only the movable (unfixed) slots of each affected order before rescheduling.
        for block in order.plan.blocks():
            if block.step not in fixed:
                for slot in block.slots():
                    key = (block.resource, slot)
                    if calendar.occupied.get(key) == order.order_id:
                        del calendar.occupied[key]

    # Block any outage slots that were previously occupied by affected orders.
    blocked_slots.extend(calendar.block_outage(outage))

    changes: list[OrderRecoveryChange] = []
    for order in sorted(affected, key=lambda o: (to_ist(o.promised_due), o.order_id)):
        fixed = fixed_by_order[order.order_id]
        req = OrderRequest(order_id=order.order_id, product=order.product, durations=order.durations)
        promised_rounded = round_down_15(order.promised_due)

        first_try = _schedule_with_fixed(
            order=req,
            due=order.promised_due,
            now=now_ist,
            calendar=calendar,
            fixed=fixed,
        )

        if first_try.feasible and first_try.plan is not None:
            for block in first_try.plan.blocks():
                if block.step not in fixed:
                    calendar.reserve_block(block, order.order_id)
            outcome = (
                RecoveryOutcome.KEPT_PROMISE
                if first_try.plan.due == promised_rounded
                else RecoveryOutcome.RESCHEDULED
            )
            changes.append(
                OrderRecoveryChange(
                    order_id=order.order_id,
                    promised_due=promised_rounded,
                    outcome=outcome,
                    old_plan=order.plan,
                    new_plan=first_try.plan,
                    reason=None,
                    draft_message=_draft_message(order, outage, outcome, first_try.plan),
                )
            )
            continue

        alt_plan = _search_next_slot(
            order=req,
            after_due=order.promised_due,
            now=now_ist,
            calendar=calendar,
            fixed=fixed,
            allow_next_day=(len(fixed) == 0),
        )
        if alt_plan is not None:
            for block in alt_plan.blocks():
                if block.step not in fixed:
                    calendar.reserve_block(block, order.order_id)
            changes.append(
                OrderRecoveryChange(
                    order_id=order.order_id,
                    promised_due=promised_rounded,
                    outcome=RecoveryOutcome.RESCHEDULED,
                    old_plan=order.plan,
                    new_plan=alt_plan,
                    reason=None,
                    draft_message=_draft_message(order, outage, RecoveryOutcome.RESCHEDULED, alt_plan),
                )
            )
        else:
            changes.append(
                OrderRecoveryChange(
                    order_id=order.order_id,
                    promised_due=promised_rounded,
                    outcome=RecoveryOutcome.UNFULFILLABLE,
                    old_plan=order.plan,
                    new_plan=None,
                    reason=first_try.reason,
                    draft_message=_draft_message(order, outage, RecoveryOutcome.UNFULFILLABLE, None),
                )
            )

    return RecoveryPlan(
        outage=outage,
        blocked_slots=tuple(sorted(set(blocked_slots), key=lambda item: (item[0].value, item[1]))),
        changes=tuple(changes),
        unaffected_order_ids=tuple(unaffected_ids),
    )
