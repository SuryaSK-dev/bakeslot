"""Shared menu, batch durations and capacity planning for both stores."""
from datetime import datetime, timedelta
from uuid import UUID

from bakeslot.models import IST, OrderRequest, StepDurations
from bakeslot.scheduler import schedule, next_slot

MENU = {"Cocoa cupcakes": (95, 12), "Berry cupcakes": (110, 12), "Chocolate cake": (950, 1)}
STAGES = ["Confirmed", "In production", "Packed", "Out for delivery", "Delivered"]
REASONS = {"RIDER_BUSY": "The rider is unavailable for this delivery.",
           "DECORATE_BUSY": "The baker has no finishing window before dispatch.",
           "PREP_BUSY": "Prep would overlap another job or start too early.",
           "OVEN_BUSY": "No oven window leaves enough cooling time.",
           "OUTSIDE_HOURS": "This batch needs more time within working hours.",
           "PAST_DUE": "The requested time has passed.",
           "TOO_SOON": "At least one step would have to start in the past."}


def check(condition, message="Please review the order details."):
    if not condition:
        raise ValueError(message)


def intake(data, now):
    product = data["product"]
    price, capacity = MENU[product]
    qty = data["qty"]
    check(type(qty) is int and 1 <= qty <= capacity * 6)
    due = datetime.fromisoformat(data["due"])
    check(due.tzinfo is None and due.minute % 15 == due.second == due.microsecond == 0)
    due = due.replace(tzinfo=IST)
    check(now < due <= now + timedelta(days=366), "Choose a future date within a year.")
    fields = {k: data[k].strip() for k in ("name", "address", "note")}
    check(fields["name"] and fields["address"] and all(len(v) <= 200 for v in fields.values()))
    return dict(**fields, id=str(UUID(data["id"])), owner=str(UUID(data["owner"])),
                product=product, qty=qty, total=qty * price, trays=(qty+capacity-1)//capacity,
                requested=due.isoformat(), status="Review", history=["Request received by bakery"])


def recipe(row):
    n = row["trays"]
    cake = row["product"] == "Chocolate cake"
    return StepDurations(15 + 15*n, (45 if cake else 30)*n, 60 if cake else 30,
                              (45 if cake else 15)*n, 30)


def find_plan(row, calendar, now, evidence=None):
    durations = recipe(row)
    request = OrderRequest(row["id"], row["product"], durations)
    due = datetime.fromisoformat(row["requested"])
    result = schedule(request, due, now, calendar)
    plan = result.plan or next_slot(request, due, now, calendar)
    reason = REASONS.get(result.reason, "The requested time fits the kitchen schedule."
                         if result.feasible else "The requested time is unavailable.")
    if result.reason == "RIDER_BUSY":
        start = due - timedelta(minutes=durations.ride)
        reason = f"The rider is unavailable for the required {start:%H:%M}–{due:%H:%M} trip."
    if evidence is not None:
        # Mirror the scheduler's short-circuit order. Later checks have no result.
        stages = [("Delivery", durations.ride, "RIDER_BUSY"),
                  ("Decorating", durations.decorate, "DECORATE_BUSY"),
                  ("Oven", durations.bake, "OVEN_BUSY"),
                  ("Prep", durations.prep, "PREP_BUSY")]
        blocked = next((i for i, stage in enumerate(stages) if result.reason == stage[2]), None)
        evidence.update(reason=reason, cooling=durations.cool, checks=[
            dict(label=label, minutes=minutes,
                 state="Fits" if result.feasible or (blocked is not None and i < blocked)
                 else "Blocked" if i == blocked else "Unchecked")
            for i, (label, minutes, _) in enumerate(stages)
        ])
    return plan, reason


def propose(row, calendar, now):
    plan, reason = find_plan(row, calendar, now)
    return describe(row, plan, recipe(row), reason) if plan else None


def describe(row, plan, durations, reason):
    n = row["trays"]
    steps = []
    def add(label, start, end, resource):
        steps.append(dict(label=label, start=start.isoformat(), end=end.isoformat(), resource=resource))
    add("Prep", plan.prep.start, plan.prep.end, "BAKER")
    for i in range(n):
        start = plan.bake.start + timedelta(minutes=i*durations.bake//n)
        add(f"Tray {i+1}", start, start + timedelta(minutes=durations.bake//n), "OVEN")
    add("Cool", plan.cool_start, plan.cool_end, None)
    add("Decorate", plan.decorate.start, plan.decorate.end, "BAKER")
    add("Deliver", plan.ride.start, plan.ride.end, "RIDER")
    return dict(due=plan.due.isoformat(), steps=steps,
                reason=reason)
