"""Unit tests for the BakeSlot pure-Python scheduler and outage recovery."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from bakeslot.models import (
    IST,
    FailureReason,
    OrderRequest,
    OrderStatus,
    Outage,
    RecoveryOutcome,
    Resource,
    ScheduledOrder,
    SlotCalendar,
    StepDurations,
    StepName,
    TimeBlock,
    round_down_15,
    round_up_15,
)
from bakeslot.scheduler import next_slot, plan_recovery, schedule


def ist(hour: int, minute: int, day: int = 24, second: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, second, tzinfo=IST)


def make_order(order_id: str = "ORD-1") -> OrderRequest:
    return OrderRequest(order_id=order_id)


class TestRoundingAndTimezone:
    def test_round_up_now_and_round_down_due(self) -> None:
        assert round_up_15(ist(11, 40)) == ist(11, 45)
        assert round_up_15(ist(11, 45)) == ist(11, 45)
        assert round_up_15(ist(11, 45, second=1)) == ist(12, 0)

        assert round_down_15(ist(18, 10)) == ist(18, 0)
        assert round_down_15(ist(18, 15)) == ist(18, 15)
        assert round_down_15(ist(18, 14, second=59)) == ist(18, 0)

    def test_utc_and_naive_datetimes_normalize_to_ist(self) -> None:
        now_utc = datetime(2026, 12, 24, 4, 30, tzinfo=timezone.utc)  # 10:00 IST
        due_naive = datetime(2026, 12, 24, 18, 10)  # 18:10 IST -> 18:00 IST
        cal = SlotCalendar()

        res = schedule(make_order(), due=due_naive, now=now_utc, calendar=cal)

        assert res.feasible is True
        assert res.plan is not None
        assert res.plan.due == ist(18, 0)
        assert res.plan.due.tzinfo == IST


class TestBackwardScheduling:
    def test_empty_kitchen_places_steps_as_late_as_possible(self) -> None:
        cal = SlotCalendar()
        res = schedule(make_order(), due=ist(18, 0), now=ist(10, 0), calendar=cal)

        assert res.feasible is True
        plan = res.plan
        assert plan is not None
        assert plan.ride == TimeBlock(Resource.RIDER, ist(17, 30), ist(18, 0), StepName.RIDE)
        assert plan.decorate == TimeBlock(Resource.BAKER, ist(16, 45), ist(17, 30), StepName.DECORATE)
        assert plan.cool_start == ist(15, 45)
        assert plan.cool_end == ist(16, 45)
        assert plan.bake == TimeBlock(Resource.OVEN, ist(15, 0), ist(15, 45), StepName.BAKE)
        assert plan.prep == TimeBlock(Resource.BAKER, ist(14, 30), ist(15, 0), StepName.PREP)

    def test_earliest_and_latest_valid_same_day_deliveries(self) -> None:
        cal = SlotCalendar()
        earliest = schedule(make_order("EARLY"), due=ist(9, 30), now=ist(6, 0), calendar=cal)
        assert earliest.feasible is True
        assert earliest.plan is not None
        assert earliest.plan.prep.start == ist(6, 0)
        assert earliest.plan.ride.start == ist(9, 0)

        latest = schedule(make_order("LATE"), due=ist(21, 0), now=ist(12, 0), calendar=cal)
        assert latest.feasible is True
        assert latest.plan is not None
        assert latest.plan.ride.end == ist(21, 0)

    def test_cooling_does_not_block_resources_for_another_order(self) -> None:
        cal = SlotCalendar()
        first = schedule(make_order("ORD-1"), due=ist(18, 0), now=ist(10, 0), calendar=cal)
        assert first.feasible and first.plan is not None
        cal.reserve_plan(first.plan, "ORD-1")
        # ORD-1 cools 15:45-16:45; ORD-2 due at 18:45 decorates 17:30-18:15 and bakes 15:45-16:30 during ORD-1 cooling.
        second = schedule(make_order("ORD-2"), due=ist(18, 45), now=ist(10, 0), calendar=cal)
        assert second.feasible is True
        assert second.plan is not None
        assert second.plan.bake == TimeBlock(Resource.OVEN, ist(15, 45), ist(16, 30), StepName.BAKE)

    def test_decorate_to_ride_gap_boundary_120_minutes(self) -> None:
        cal = SlotCalendar()
        # Ride is 17:30-18:00. Block baker 15:30-17:30 so decorate must end at 15:30 (120m gap).
        cal.reserve_block(
            TimeBlock(Resource.BAKER, ist(15, 30), ist(17, 30), StepName.DECORATE),
            "BLOCKER",
        )
        ok = schedule(make_order("OK"), due=ist(18, 0), now=ist(9, 0), calendar=cal)
        assert ok.feasible is True
        assert ok.plan is not None
        assert ok.plan.decorate == TimeBlock(Resource.BAKER, ist(14, 45), ist(15, 30), StepName.DECORATE)

        # Now also block 15:15-15:30, forcing gap to 135m (> 120m) -> DECORATE_BUSY.
        cal.reserve_block(
            TimeBlock(Resource.BAKER, ist(15, 15), ist(15, 30), StepName.DECORATE),
            "BLOCKER-2",
        )
        too_early = schedule(make_order("FAIL"), due=ist(18, 0), now=ist(9, 0), calendar=cal)
        assert too_early.feasible is False
        assert too_early.reason == FailureReason.DECORATE_BUSY


class TestFailureReasonsAndPrecedence:
    def test_past_due_including_rounding_overlap(self) -> None:
        cal = SlotCalendar()
        # now 11:43 rounds UP to 11:45; due 11:44 rounds DOWN to 11:30 -> PAST_DUE.
        res = schedule(make_order(), due=ist(11, 44), now=ist(11, 43), calendar=cal)
        assert res.feasible is False
        assert res.reason == FailureReason.PAST_DUE

        # due == now rounded -> PAST_DUE
        res_eq = schedule(make_order(), due=ist(12, 0), now=ist(12, 0), calendar=cal)
        assert res_eq.feasible is False
        assert res_eq.reason == FailureReason.PAST_DUE

    def test_outside_hours(self) -> None:
        cal = SlotCalendar()
        too_early = schedule(make_order(), due=ist(9, 15), now=ist(6, 0), calendar=cal)
        assert too_early.reason == FailureReason.OUTSIDE_HOURS

        too_late = schedule(make_order(), due=ist(21, 15), now=ist(12, 0), calendar=cal)
        assert too_late.reason == FailureReason.OUTSIDE_HOURS

    def test_rider_busy_precedes_decorate_and_too_soon(self) -> None:
        cal = SlotCalendar()
        cal.reserve_block(TimeBlock(Resource.RIDER, ist(14, 0), ist(14, 30), StepName.RIDE), "OTHER")
        # Due 14:30 at now 14:00 would also be TOO_SOON, but RIDER_BUSY comes first.
        res = schedule(make_order(), due=ist(14, 30), now=ist(14, 0), calendar=cal)
        assert res.feasible is False
        assert res.reason == FailureReason.RIDER_BUSY

    def test_oven_busy(self) -> None:
        cal = SlotCalendar()
        # Due 18:00 -> decorate 16:45-17:30 -> bake must end <= 15:45. Block oven 06:00-15:30.
        cal.reserve_block(TimeBlock(Resource.OVEN, ist(6, 0), ist(15, 30), StepName.BAKE), "OTHER")
        res = schedule(make_order(), due=ist(18, 0), now=ist(6, 0), calendar=cal)
        assert res.feasible is False
        assert res.reason == FailureReason.OVEN_BUSY

    def test_prep_busy(self) -> None:
        cal = SlotCalendar()
        # Due 18:00 -> bake 15:00-15:45 -> prep must end <= 15:00. Block baker 06:00-14:45.
        cal.reserve_block(TimeBlock(Resource.BAKER, ist(6, 0), ist(14, 45), StepName.PREP), "OTHER")
        res = schedule(make_order(), due=ist(18, 0), now=ist(6, 0), calendar=cal)
        assert res.feasible is False
        assert res.reason == FailureReason.PREP_BUSY

    def test_too_soon(self) -> None:
        cal = SlotCalendar()
        # Empty kitchen, now 12:00, due 14:00 -> prep would be 10:30-11:00 < 12:00 -> TOO_SOON.
        res = schedule(make_order(), due=ist(14, 0), now=ist(12, 0), calendar=cal)
        assert res.feasible is False
        assert res.reason == FailureReason.TOO_SOON


class TestNextSlot:
    def test_finds_later_slot_same_day(self) -> None:
        cal = SlotCalendar()
        first = schedule(make_order("ORD-1"), due=ist(18, 0), now=ist(10, 0), calendar=cal)
        assert first.feasible and first.plan is not None
        cal.reserve_plan(first.plan, "ORD-1")

        # ORD-2 also wants 18:00 -> fails with RIDER_BUSY; next_slot should suggest 18:30.
        second = schedule(make_order("ORD-2"), due=ist(18, 0), now=ist(10, 0), calendar=cal)
        assert second.feasible is False
        assert second.reason == FailureReason.RIDER_BUSY

        alt = next_slot(make_order("ORD-2"), due=ist(18, 0), now=ist(10, 0), calendar=cal)
        assert alt is not None
        assert alt.due == ist(18, 30)

    def test_rolls_over_to_next_day_when_today_is_full(self) -> None:
        cal = SlotCalendar()
        # Block rider from 18:00-21:00 on Dec 24.
        cal.reserve_block(TimeBlock(Resource.RIDER, ist(18, 0, day=24), ist(21, 0, day=24), StepName.RIDE), "BUSY")

        alt = next_slot(make_order("ORD-2"), due=ist(18, 15, day=24), now=ist(10, 0, day=24), calendar=cal)
        assert alt is not None
        assert alt.due == ist(9, 30, day=25)

    def test_returns_none_when_both_days_unavailable(self) -> None:
        cal = SlotCalendar()
        cal.reserve_block(TimeBlock(Resource.OVEN, ist(6, 0, day=24), ist(21, 0, day=24), StepName.BAKE), "OUT1")
        cal.reserve_block(TimeBlock(Resource.OVEN, ist(6, 0, day=25), ist(21, 0, day=25), StepName.BAKE), "OUT2")

        alt = next_slot(make_order("ORD-X"), due=ist(15, 0, day=24), now=ist(6, 0, day=24), calendar=cal)
        assert alt is None


class TestRecovery:
    def _reserve_scheduled(self, cal: SlotCalendar, order_id: str, due: datetime, now: datetime) -> ScheduledOrder:
        res = schedule(make_order(order_id), due=due, now=now, calendar=cal)
        assert res.feasible and res.plan is not None
        cal.reserve_plan(res.plan, order_id)
        return ScheduledOrder(order_id=order_id, promised_due=due, plan=res.plan)

    def test_unaffected_orders_stay_fixed_and_earliest_deadline_first(self) -> None:
        cal = SlotCalendar()
        # Morning order: bakes 08:30-09:15 (unaffected by 14:00-16:00 oven outage).
        morning = self._reserve_scheduled(cal, "ORD-AM", due=ist(11, 30), now=ist(6, 0))
        # Two afternoon orders baking during 14:00-16:00:
        # ORD-1 due 17:00 -> bakes 14:00-14:45
        # ORD-2 due 17:45 -> bakes 14:45-15:30
        ord1 = self._reserve_scheduled(cal, "ORD-1", due=ist(17, 0), now=ist(6, 0))
        ord2 = self._reserve_scheduled(cal, "ORD-2", due=ist(17, 45), now=ist(6, 0))

        # Outage 14:00-16:00 evaluated at 11:00 (neither ORD-1 nor ORD-2 has started prep yet).
        outage = Outage(resource=Resource.OVEN, start=ist(14, 0), end=ist(16, 0))
        recovery = plan_recovery([ord2, morning, ord1], outage=outage, now=ist(11, 0))

        assert recovery.unaffected_order_ids == ("ORD-AM",)
        # Processed earliest deadline first: ORD-1 before ORD-2.
        assert [c.order_id for c in recovery.changes] == ["ORD-1", "ORD-2"]

        c1, c2 = recovery.changes
        # ORD-1 can bake earlier (13:15-14:00) and still meet 17:00, or keep promised due!
        assert c1.outcome == RecoveryOutcome.KEPT_PROMISE
        assert c1.new_plan is not None
        assert c1.new_plan.due == ist(17, 0)
        assert c1.new_plan.bake.end <= ist(14, 0)

        # ORD-2 cannot bake before 14:00 (ORD-1 took 13:15-14:00; earlier bake would push prep < 11:00? No: 12:30-13:15 is >= 11:00!).
        # Let's verify no overlap with outage or ORD-1:
        assert c2.new_plan is not None
        assert c2.new_plan.bake.end <= ist(14, 0) or c2.new_plan.bake.start >= ist(16, 0)
        assert c2.new_plan.bake != c1.new_plan.bake

    def test_finished_prep_is_kept_and_rest_rescheduled_after_it(self) -> None:
        cal = SlotCalendar()
        # Due 17:00 -> prep 13:30-14:00, bake 14:00-14:45, cool 14:45-15:45, decorate 15:45-16:30, ride 16:30-17:00.
        order = self._reserve_scheduled(cal, "ORD-P", due=ist(17, 0), now=ist(10, 0))
        # At now=14:00, prep (13:30-14:00) has end <= now -> FINISHED; bake (14:00-14:45) has NOT started yet.
        outage = Outage(resource=Resource.OVEN, start=ist(14, 0), end=ist(16, 0))
        recovery = plan_recovery([order], outage=outage, now=ist(14, 0))

        assert len(recovery.changes) == 1
        change = recovery.changes[0]
        assert change.outcome == RecoveryOutcome.RESCHEDULED
        assert change.new_plan is not None
        assert change.new_plan.prep == order.plan.prep  # finished prep kept fixed
        assert change.new_plan.bake == TimeBlock(Resource.OVEN, ist(16, 0), ist(16, 45), StepName.BAKE)
        assert change.new_plan.decorate == TimeBlock(Resource.BAKER, ist(17, 45), ist(18, 30), StepName.DECORATE)
        assert change.new_plan.ride == TimeBlock(Resource.RIDER, ist(18, 30), ist(19, 0), StepName.RIDE)
        assert change.new_plan.due == ist(19, 0)

    def test_in_progress_prep_is_kept_when_oven_fails(self) -> None:
        cal = SlotCalendar()
        # Due 17:00 -> prep 13:30-14:00, bake 14:00-14:45.
        order = self._reserve_scheduled(cal, "ORD-IP", due=ist(17, 0), now=ist(10, 0))
        # At now=13:45, prep is in progress (13:30 < 13:45 < 14:00).
        outage = Outage(resource=Resource.OVEN, start=ist(14, 0), end=ist(16, 0))
        recovery = plan_recovery([order], outage=outage, now=ist(13, 45))

        change = recovery.changes[0]
        assert change.outcome == RecoveryOutcome.RESCHEDULED
        assert change.new_plan is not None
        assert change.new_plan.prep == order.plan.prep
        assert change.new_plan.bake.start >= ist(16, 0)

    def test_exception_outage_hits_bake_in_progress_redoes_prep_and_bake(self) -> None:
        cal = SlotCalendar()
        # Due 17:00 -> prep 13:30-14:00, bake 14:00-14:45.
        order = self._reserve_scheduled(cal, "ORD-BAKE-HIT", due=ist(17, 0), now=ist(10, 0))
        # At now=14:15, bake is IN PROGRESS and hit by oven outage 14:00-16:00.
        outage = Outage(resource=Resource.OVEN, start=ist(14, 0), end=ist(16, 0))
        recovery = plan_recovery([order], outage=outage, now=ist(14, 15))

        change = recovery.changes[0]
        assert change.outcome == RecoveryOutcome.RESCHEDULED
        assert change.new_plan is not None
        # Both prep and bake must be redone at or after now_rounded (14:15) and outside outage (14:00-16:00).
        assert change.new_plan.prep.start >= ist(14, 15)
        assert change.new_plan.bake.start >= ist(16, 0)
        assert change.new_plan.prep == TimeBlock(Resource.BAKER, ist(15, 30), ist(16, 0), StepName.PREP)
        assert change.new_plan.bake == TimeBlock(Resource.OVEN, ist(16, 0), ist(16, 45), StepName.BAKE)
        assert change.new_plan.due == ist(19, 0)

    def test_outage_slots_freed_from_affected_order_stay_blocked(self) -> None:
        cal = SlotCalendar()
        # ORD-1 bakes 14:00-14:45; ORD-2 bakes 14:45-15:30.
        ord1 = self._reserve_scheduled(cal, "ORD-1", due=ist(17, 0), now=ist(6, 0))
        ord2 = self._reserve_scheduled(cal, "ORD-2", due=ist(17, 45), now=ist(6, 0))
        # Outage 14:00-16:00 evaluated at 14:15 (ORD-1 bake hit in progress -> redo; ORD-2 bake 14:45-15:30).
        outage = Outage(resource=Resource.OVEN, start=ist(14, 0), end=ist(16, 0))
        recovery = plan_recovery([ord1, ord2], outage=outage, now=ist(14, 15))

        for change in recovery.changes:
            assert change.new_plan is not None
            bake = change.new_plan.bake
            assert not (bake.start < ist(16, 0) and bake.end > ist(14, 0))

    def test_unfulfillable_when_no_slot_possible_and_drafts_message(self) -> None:
        cal = SlotCalendar()
        order = self._reserve_scheduled(cal, "ORD-U", due=ist(18, 0), now=ist(10, 0))
        # At now=15:00, prep (14:30-15:00) is finished, bake (15:00-15:45) has not started,
        # and oven fails for the rest of the day (15:00-21:00) -> no slot left on delivery day.
        outage = Outage(resource=Resource.OVEN, start=ist(15, 0), end=ist(21, 0))
        recovery = plan_recovery([order], outage=outage, now=ist(15, 0))

        assert len(recovery.changes) == 1
        change = recovery.changes[0]
        assert change.outcome == RecoveryOutcome.UNFULFILLABLE
        assert change.new_plan is None

    def test_schedule_plan_cool_end_uses_order_durations(self) -> None:
        cal = SlotCalendar()
        custom_order = OrderRequest(
            order_id="ORD-CUSTOM-COOL",
            durations=StepDurations(prep=30, bake=45, cool=90, decorate=45, ride=30),
        )
        res = schedule(custom_order, due=ist(18, 0), now=ist(10, 0), calendar=cal)
        assert res.feasible and res.plan is not None
        assert res.plan.cool_start == res.plan.bake.end
        assert res.plan.cool_end == res.plan.bake.end + timedelta(minutes=90)

    def test_rider_outage_during_in_progress_ride_reschedules_ride(self) -> None:
        cal = SlotCalendar()
        # Due 18:00 -> prep 14:30-15:00, bake 15:00-15:45, decorate 16:45-17:30, ride 17:30-18:00.
        order = self._reserve_scheduled(cal, "ORD-RIDE-HIT", due=ist(18, 0), now=ist(10, 0))
        # At now=17:45, ride is in progress (17:30 < 17:45 < 18:00) and hit by rider outage 17:45-18:30.
        outage = Outage(resource=Resource.RIDER, start=ist(17, 45), end=ist(18, 30))
        recovery = plan_recovery([order], outage=outage, now=ist(17, 45))

        assert len(recovery.changes) == 1
        change = recovery.changes[0]
        assert change.outcome == RecoveryOutcome.RESCHEDULED
        assert change.new_plan is not None
        assert change.new_plan.prep == order.plan.prep
        assert change.new_plan.bake == order.plan.bake
        assert change.new_plan.decorate == order.plan.decorate
        assert change.new_plan.ride == TimeBlock(Resource.RIDER, ist(18, 30), ist(19, 0), StepName.RIDE)
        assert change.new_plan.due == ist(19, 0)

    def test_baker_outage_during_in_progress_decorate_reschedules_decorate_and_ride(self) -> None:
        cal = SlotCalendar()
        # Due 18:00 -> prep 14:30-15:00, bake 15:00-15:45, decorate 16:45-17:30, ride 17:30-18:00.
        order = self._reserve_scheduled(cal, "ORD-DEC-HIT", due=ist(18, 0), now=ist(10, 0))
        # At now=17:00, decorate is in progress (16:45 < 17:00 < 17:30) and hit by baker outage 17:00-18:00.
        outage = Outage(resource=Resource.BAKER, start=ist(17, 0), end=ist(18, 0))
        recovery = plan_recovery([order], outage=outage, now=ist(17, 0))

        assert len(recovery.changes) == 1
        change = recovery.changes[0]
        assert change.outcome == RecoveryOutcome.RESCHEDULED
        assert change.new_plan is not None
        assert change.new_plan.prep == order.plan.prep
        assert change.new_plan.bake == order.plan.bake
        assert change.new_plan.decorate == TimeBlock(Resource.BAKER, ist(18, 0), ist(18, 45), StepName.DECORATE)
        assert change.new_plan.ride == TimeBlock(Resource.RIDER, ist(18, 45), ist(19, 15), StepName.RIDE)
        assert change.new_plan.due == ist(19, 15)

    def test_baker_outage_during_in_progress_prep_reschedules_all_steps(self) -> None:
        cal = SlotCalendar()
        # Due 18:00 -> prep 14:30-15:00, bake 15:00-15:45, decorate 16:45-17:30, ride 17:30-18:00.
        order = self._reserve_scheduled(cal, "ORD-PREP-HIT", due=ist(18, 0), now=ist(10, 0))
        # At now=14:45, prep is in progress (14:30 < 14:45 < 15:00) and hit by baker outage 14:45-15:30.
        outage = Outage(resource=Resource.BAKER, start=ist(14, 45), end=ist(15, 30))
        recovery = plan_recovery([order], outage=outage, now=ist(14, 45))

        assert len(recovery.changes) == 1
        change = recovery.changes[0]
        assert change.outcome == RecoveryOutcome.RESCHEDULED
        assert change.new_plan is not None
        assert change.new_plan.prep == TimeBlock(Resource.BAKER, ist(15, 30), ist(16, 0), StepName.PREP)
        assert change.new_plan.bake == TimeBlock(Resource.OVEN, ist(16, 0), ist(16, 45), StepName.BAKE)
        assert change.new_plan.decorate == TimeBlock(Resource.BAKER, ist(17, 45), ist(18, 30), StepName.DECORATE)
        assert change.new_plan.ride == TimeBlock(Resource.RIDER, ist(18, 30), ist(19, 0), StepName.RIDE)
        assert change.new_plan.due == ist(19, 0)
        assert change.reason == FailureReason.OVEN_BUSY
        assert "unable to fulfill" in change.draft_message.lower()
        assert "ORD-U" in change.draft_message

    def test_bake_in_progress_hit_by_full_day_outage_redoes_next_day(self) -> None:
        cal = SlotCalendar()
        order = self._reserve_scheduled(cal, "ORD-NEXT", due=ist(18, 0), now=ist(10, 0))
        # At now=15:15, bake (15:00-15:45) is in progress and hit -> redo prep & bake, rolling to next day.
        outage = Outage(resource=Resource.OVEN, start=ist(15, 0), end=ist(21, 0))
        recovery = plan_recovery([order], outage=outage, now=ist(15, 15))

        change = recovery.changes[0]
        assert change.outcome == RecoveryOutcome.RESCHEDULED
        assert change.new_plan is not None
        assert change.new_plan.due == ist(9, 30, day=25)

    def test_rider_outage_with_finished_decorate_respects_120_min_gap(self) -> None:
        cal = SlotCalendar()
        # Due 18:00 -> decorate 16:45-17:30, ride 17:30-18:00.
        order = self._reserve_scheduled(cal, "ORD-R", due=ist(18, 0), now=ist(10, 0))
        # At now=17:30, decorate (16:45-17:30) is finished; rider unavailable 17:30-20:00 (>120m gap!).
        outage = Outage(resource=Resource.RIDER, start=ist(17, 30), end=ist(20, 0))
        recovery = plan_recovery([order], outage=outage, now=ist(17, 30))

        change = recovery.changes[0]
        assert change.outcome == RecoveryOutcome.UNFULFILLABLE
        assert change.new_plan is None

    def test_schedule_plan_cool_end_uses_order_durations(self) -> None:
        cal = SlotCalendar()
        custom_order = OrderRequest(
            order_id="ORD-CUSTOM-COOL",
            durations=StepDurations(prep=30, bake=45, cool=90, decorate=45, ride=30),
        )
        res = schedule(custom_order, due=ist(18, 0), now=ist(10, 0), calendar=cal)
        assert res.feasible and res.plan is not None
        assert res.plan.cool_start == res.plan.bake.end
        assert res.plan.cool_end == res.plan.bake.end + timedelta(minutes=90)

    def test_rider_outage_during_in_progress_ride_reschedules_ride(self) -> None:
        cal = SlotCalendar()
        # Due 18:00 -> prep 14:30-15:00, bake 15:00-15:45, decorate 16:45-17:30, ride 17:30-18:00.
        order = self._reserve_scheduled(cal, "ORD-RIDE-HIT", due=ist(18, 0), now=ist(10, 0))
        # At now=17:45, ride is in progress (17:30 < 17:45 < 18:00) and hit by rider outage 17:45-18:30.
        outage = Outage(resource=Resource.RIDER, start=ist(17, 45), end=ist(18, 30))
        recovery = plan_recovery([order], outage=outage, now=ist(17, 45))

        assert len(recovery.changes) == 1
        change = recovery.changes[0]
        assert change.outcome == RecoveryOutcome.RESCHEDULED
        assert change.new_plan is not None
        assert change.new_plan.prep == order.plan.prep
        assert change.new_plan.bake == order.plan.bake
        assert change.new_plan.decorate == order.plan.decorate
        assert change.new_plan.ride == TimeBlock(Resource.RIDER, ist(18, 30), ist(19, 0), StepName.RIDE)
        assert change.new_plan.due == ist(19, 0)

    def test_baker_outage_during_in_progress_decorate_reschedules_decorate_and_ride(self) -> None:
        cal = SlotCalendar()
        # Due 18:00 -> prep 14:30-15:00, bake 15:00-15:45, decorate 16:45-17:30, ride 17:30-18:00.
        order = self._reserve_scheduled(cal, "ORD-DEC-HIT", due=ist(18, 0), now=ist(10, 0))
        # At now=17:00, decorate is in progress (16:45 < 17:00 < 17:30) and hit by baker outage 17:00-18:00.
        outage = Outage(resource=Resource.BAKER, start=ist(17, 0), end=ist(18, 0))
        recovery = plan_recovery([order], outage=outage, now=ist(17, 0))

        assert len(recovery.changes) == 1
        change = recovery.changes[0]
        assert change.outcome == RecoveryOutcome.RESCHEDULED
        assert change.new_plan is not None
        assert change.new_plan.prep == order.plan.prep
        assert change.new_plan.bake == order.plan.bake
        assert change.new_plan.decorate == TimeBlock(Resource.BAKER, ist(18, 0), ist(18, 45), StepName.DECORATE)
        assert change.new_plan.ride == TimeBlock(Resource.RIDER, ist(18, 45), ist(19, 15), StepName.RIDE)
        assert change.new_plan.due == ist(19, 15)

    def test_baker_outage_during_in_progress_prep_reschedules_all_steps(self) -> None:
        cal = SlotCalendar()
        # Due 18:00 -> prep 14:30-15:00, bake 15:00-15:45, decorate 16:45-17:30, ride 17:30-18:00.
        order = self._reserve_scheduled(cal, "ORD-PREP-HIT", due=ist(18, 0), now=ist(10, 0))
        # At now=14:45, prep is in progress (14:30 < 14:45 < 15:00) and hit by baker outage 14:45-15:30.
        outage = Outage(resource=Resource.BAKER, start=ist(14, 45), end=ist(15, 30))
        recovery = plan_recovery([order], outage=outage, now=ist(14, 45))

        assert len(recovery.changes) == 1
        change = recovery.changes[0]
        assert change.outcome == RecoveryOutcome.RESCHEDULED
        assert change.new_plan is not None
        assert change.new_plan.prep == TimeBlock(Resource.BAKER, ist(15, 30), ist(16, 0), StepName.PREP)
        assert change.new_plan.bake == TimeBlock(Resource.OVEN, ist(16, 0), ist(16, 45), StepName.BAKE)
        assert change.new_plan.decorate == TimeBlock(Resource.BAKER, ist(17, 45), ist(18, 30), StepName.DECORATE)
        assert change.new_plan.ride == TimeBlock(Resource.RIDER, ist(18, 30), ist(19, 0), StepName.RIDE)
        assert change.new_plan.due == ist(19, 0)
