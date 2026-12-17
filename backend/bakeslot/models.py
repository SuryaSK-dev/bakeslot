"""Pure-Python domain models for the BakeSlot scheduler."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from enum import Enum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    IST: tzinfo = ZoneInfo("Asia/Kolkata")
except ZoneInfoNotFoundError:
    IST = timezone(timedelta(hours=5, minutes=30), name="Asia/Kolkata")
SLOT_MINUTES = 15
SLOT_DELTA = timedelta(minutes=SLOT_MINUTES)

BAKER_START = time(6, 0)
BAKER_END = time(21, 0)
OVEN_START = time(6, 0)
OVEN_END = time(21, 0)
RIDER_START = time(9, 0)
RIDER_END = time(21, 0)

MAX_DECORATE_TO_RIDE_GAP_MINUTES = 120


class Resource(str, Enum):
    """Kitchen and delivery resources tracked in 15-minute slots."""

    BAKER = "BAKER"
    OVEN = "OVEN"
    RIDER = "RIDER"


class StepName(str, Enum):
    """Order production and delivery steps."""

    PREP = "prep"
    BAKE = "bake"
    DECORATE = "decorate"
    RIDE = "ride"


class FailureReason(str, Enum):
    """Ordered scheduling failure reasons."""

    PAST_DUE = "PAST_DUE"
    OUTSIDE_HOURS = "OUTSIDE_HOURS"
    RIDER_BUSY = "RIDER_BUSY"
    DECORATE_BUSY = "DECORATE_BUSY"
    OVEN_BUSY = "OVEN_BUSY"
    PREP_BUSY = "PREP_BUSY"
    TOO_SOON = "TOO_SOON"


class OrderStatus(str, Enum):
    """Order lifecycle statuses from the BakeSlot state machine."""

    DRAFT = "Draft"
    NEEDS_INFO = "NeedsInfo"
    CONFIRMED = "Confirmed"
    REJECTED = "Rejected"
    AT_RISK = "AtRisk"
    UNFULFILLABLE = "Unfulfillable"
    DELIVERED = "Delivered"


class RecoveryOutcome(str, Enum):
    """Outcome for an affected order during outage recovery."""

    KEPT_PROMISE = "KEPT_PROMISE"
    RESCHEDULED = "RESCHEDULED"
    UNFULFILLABLE = "UNFULFILLABLE"


@dataclass(frozen=True)
class StepDurations:
    """Durations in minutes for each step of an order."""

    prep: int = 30
    bake: int = 45
    cool: int = 60
    decorate: int = 45
    ride: int = 30


DEFAULT_DURATIONS = StepDurations()


def to_ist(dt: datetime) -> datetime:
    """Normalize a datetime to Asia/Kolkata (localizing naive datetimes as IST)."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def round_up_15(dt: datetime) -> datetime:
    """Round a datetime UP to the next 15-minute boundary in IST."""
    ist_dt = to_ist(dt)
    minute_mod = ist_dt.minute % SLOT_MINUTES
    has_sub_minute = ist_dt.second > 0 or ist_dt.microsecond > 0
    base = ist_dt.replace(second=0, microsecond=0)
    if minute_mod == 0 and not has_sub_minute:
        return base
    minutes_to_add = SLOT_MINUTES - minute_mod if minute_mod != 0 else SLOT_MINUTES
    return base + timedelta(minutes=minutes_to_add)


def round_down_15(dt: datetime) -> datetime:
    """Round a datetime DOWN to the nearest 15-minute boundary in IST."""
    ist_dt = to_ist(dt)
    floored_minute = (ist_dt.minute // SLOT_MINUTES) * SLOT_MINUTES
    return ist_dt.replace(minute=floored_minute, second=0, microsecond=0)


def iter_slots(start: datetime, end: datetime) -> list[datetime]:
    """Return 15-minute slot start timestamps covering [start, end)."""
    s = to_ist(start)
    e = to_ist(end)
    if e <= s:
        return []
    slots: list[datetime] = []
    cur = round_down_15(s)
    while cur < e:
        slots.append(cur)
        cur += SLOT_DELTA
    return slots


def working_window(resource: Resource, day: date) -> tuple[datetime, datetime]:
    """Return the [open, close) IST datetime window for a resource on a given day."""
    if resource == Resource.RIDER:
        start_t, end_t = RIDER_START, RIDER_END
    elif resource == Resource.BAKER:
        start_t, end_t = BAKER_START, BAKER_END
    else:
        start_t, end_t = OVEN_START, OVEN_END
    return (
        datetime.combine(day, start_t, tzinfo=IST),
        datetime.combine(day, end_t, tzinfo=IST),
    )


@dataclass(frozen=True)
class TimeBlock:
    """A contiguous scheduled block for a single resource."""

    resource: Resource
    start: datetime
    end: datetime
    step: StepName

    def slots(self) -> list[datetime]:
        """Return all 15-minute slot start timestamps occupied by this block."""
        return iter_slots(self.start, self.end)


@dataclass(frozen=True)
class SchedulePlan:
    """Complete feasible schedule for a single cake order."""

    due: datetime
    prep: TimeBlock
    bake: TimeBlock
    decorate: TimeBlock
    ride: TimeBlock
    cool_minutes: int = DEFAULT_DURATIONS.cool

    @property
    def cool_start(self) -> datetime:
        return self.bake.end

    @property
    def cool_end(self) -> datetime:
        return self.bake.end + timedelta(minutes=self.cool_minutes)

    def blocks(self) -> tuple[TimeBlock, TimeBlock, TimeBlock, TimeBlock]:
        """Return all resource-consuming blocks in chronological order."""
        return (self.prep, self.bake, self.decorate, self.ride)


@dataclass(frozen=True)
class ScheduleResult:
    """Result of attempting to schedule an order at a requested due time."""

    feasible: bool
    plan: SchedulePlan | None = None
    reason: FailureReason | None = None
    next_plan: SchedulePlan | None = None


@dataclass(frozen=True)
class OrderRequest:
    """Input specification for quoting or reserving a single cake order."""

    order_id: str
    product: str = "cake"
    durations: StepDurations = DEFAULT_DURATIONS


@dataclass(frozen=True)
class ScheduledOrder:
    """An existing confirmed order on the schedule."""

    order_id: str
    promised_due: datetime
    plan: SchedulePlan
    product: str = "cake"
    status: OrderStatus = OrderStatus.CONFIRMED
    durations: StepDurations = DEFAULT_DURATIONS


@dataclass(frozen=True)
class Outage:
    """A resource unavailability window."""

    resource: Resource
    start: datetime
    end: datetime
    outage_id: str = "OUTAGE"


@dataclass(frozen=True)
class OrderRecoveryChange:
    """Before/after comparison and template message for one affected order."""

    order_id: str
    promised_due: datetime
    outcome: RecoveryOutcome
    old_plan: SchedulePlan
    new_plan: SchedulePlan | None
    reason: FailureReason | None
    draft_message: str


@dataclass(frozen=True)
class RecoveryPlan:
    """Recovery proposal produced for a disruption."""

    outage: Outage
    blocked_slots: tuple[tuple[Resource, datetime], ...]
    changes: tuple[OrderRecoveryChange, ...]
    unaffected_order_ids: tuple[str, ...]


@dataclass
class SlotCalendar:
    """In-memory 15-minute slot occupancy map for BAKER, OVEN, and RIDER."""

    occupied: dict[tuple[Resource, datetime], str] = field(default_factory=dict)

    def copy(self) -> SlotCalendar:
        return SlotCalendar(occupied=dict(self.occupied))

    def is_slot_free(self, resource: Resource, slot_start: datetime) -> bool:
        s = to_ist(slot_start)
        open_dt, close_dt = working_window(resource, s.date())
        if s < open_dt or s + SLOT_DELTA > close_dt:
            return False
        return (resource, s) not in self.occupied

    def is_block_free(self, resource: Resource, start: datetime, end: datetime) -> bool:
        s = to_ist(start)
        e = to_ist(end)
        if e <= s:
            return False
        open_dt, close_dt = working_window(resource, s.date())
        if s < open_dt or e > close_dt or s.date() != (e - timedelta(microseconds=1)).date():
            return False
        return all((resource, slot) not in self.occupied for slot in iter_slots(s, e))

    def reserve_block(self, block: TimeBlock, owner: str) -> None:
        if not self.is_block_free(block.resource, block.start, block.end):
            raise ValueError(f"Cannot reserve {block}; one or more slots unavailable")
        for slot in block.slots():
            self.occupied[(block.resource, slot)] = owner

    def reserve_plan(self, plan: SchedulePlan, order_id: str) -> None:
        for block in plan.blocks():
            for slot in block.slots():
                if not self.is_slot_free(block.resource, slot):
                    raise ValueError(f"Slot {(block.resource, slot)} is unavailable for {order_id}")
        for block in plan.blocks():
            self.reserve_block(block, order_id)

    def release_owner(self, owner: str, from_time: datetime | None = None) -> list[tuple[Resource, datetime]]:
        cutoff = to_ist(from_time) if from_time is not None else None
        removed: list[tuple[Resource, datetime]] = []
        for key, holder in list(self.occupied.items()):
            if holder == owner and (cutoff is None or key[1] >= cutoff):
                removed.append(key)
                del self.occupied[key]
        return removed

    def block_outage(self, outage: Outage) -> list[tuple[Resource, datetime]]:
        """Block all currently free slots overlapping the outage within working hours."""
        s = to_ist(outage.start)
        e = to_ist(outage.end)
        newly_blocked: list[tuple[Resource, datetime]] = []
        for slot in iter_slots(s, e):
            open_dt, close_dt = working_window(outage.resource, slot.date())
            if slot >= open_dt and slot + SLOT_DELTA <= close_dt:
                key = (outage.resource, slot)
                if key not in self.occupied:
                    self.occupied[key] = outage.outage_id
                    newly_blocked.append(key)
        return newly_blocked

    @classmethod
    def from_orders(
        cls,
        orders: list[ScheduledOrder],
        outages: list[Outage] | None = None,
    ) -> SlotCalendar:
        calendar = cls()
        for order in orders:
            if order.status in (OrderStatus.REJECTED, OrderStatus.UNFULFILLABLE):
                continue
            calendar.reserve_plan(order.plan, order.order_id)
        for outage in outages or []:
            calendar.block_outage(outage)
        return calendar
