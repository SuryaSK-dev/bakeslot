"""One in-memory guest kitchen per worker. No persistent storage, SDKs or credentials."""
import json
import re
from dataclasses import replace
from datetime import datetime
from uuid import uuid4

from bakeslot.batches import MENU, STAGES, check, describe, find_plan, intake, recipe
from bakeslot.models import (IST, SLOT_DELTA, OrderRequest, OrderStatus, Outage,
                             Resource, ScheduledOrder, SlotCalendar)
from bakeslot.parser import parse_order_text
from bakeslot.scheduler import next_slot, plan_recovery, schedule
from winter import WinterService


def iso(value):
    return value.isoformat()


def blocks(plan):
    return {b.step.value: dict(resource=b.resource, start=iso(b.start), end=iso(b.end))
            for b in plan.blocks()}


def ticket(order):
    return dict(order_id=order.order_id, product=order.product, due=iso(order.plan.due),
                status=order.status, schedule=blocks(order.plan), version=1)


def read_draft(text, now):
    match = re.search(r"\b(\d+)\s+(cocoa cupcakes?|berry cupcakes?|chocolate cakes?)\b", text, re.I)
    check(match, "Try 24 cocoa cupcakes tomorrow at 6 pm.")
    product = next(p for p in MENU if p.lower().rstrip("s") == match[2].lower().rstrip("s"))
    check(1 <= int(match[1]) <= MENU[product][1] * 6, "Choose up to six trays.")
    return dict(product=product, qty=int(match[1]), due=parse_order_text(text, now).due, engine="Rules")


class Kitchen:
    def __init__(self):
        self.rows = {}
        self.bookings = {}
        self.outages = []
        self.preview = None
        self.winter = WinterService()

    def calendar(self):
        return SlotCalendar.from_orders(list(self.bookings.values()), self.outages)

    def desk(self, data, now):
        action = data["action"]
        if action == "draft":
            return read_draft(data["text"], now)
        if action == "submit":
            row = intake(data, now)
            row.update(rev=1, version=1)
            self.rows.setdefault(row["id"], row)
        elif action != "list":
            self.change(data, now)
        if action != "list":
            self.preview = None
        result = []
        calendar = self.calendar()
        for saved in reversed(self.rows.values()):
            row = dict(saved)
            if row["status"] in ("Review", "Time offered"):
                evidence = {}
                plan, reason = find_plan(row, calendar, now, evidence)
                row["plan"] = describe(row, plan, recipe(row), reason) if plan else None
                if row["status"] == "Time offered" and (not plan or row["offered"] != iso(plan.due)):
                    saved.update(status="Review", rev=saved["rev"]+1)
                    saved["history"].append("Capacity changed. Returned to the bakery for review.")
                    row.update(saved)
                if data["view"] == "baker":
                    row["evidence"] = evidence
            if data["view"] == "baker" and row["status"] != "Delivered":
                if row.get("followup") == "call":
                    row["attention"] = ["Call requested", "Review the revised delivery with the customer."]
                elif row.get("followup") == "pending":
                    row["attention"] = ["Time changed", "Waiting for the customer to acknowledge."]
                elif row["status"] == "Unfulfillable":
                    row["attention"] = ["Call customer", "Arrange another delivery time."]
            result.append(row)
        return {"orders": result}

    def change(self, data, now):
        uid, action = data["id"], data["action"]
        row = self.rows[uid]
        state = row["status"]
        check((row["rev"], state) == (data["rev"], data["status"]), "Review the latest request.")
        if action == "decline":
            check(state in ("Review", "Time offered"))
            row.update(status="Declined", plan=None)
        elif action in ("approve", "accept"):
            check((state, action) in [("Review","approve"), ("Time offered","accept")])
            plan, reason = find_plan(row, self.calendar(), now)
            check(plan, "No available time. Try another date.")
            shown = describe(row, plan, recipe(row), reason)
            check(shown == data["plan"], "The plan changed. Review the new time.")
            if action == "approve" and iso(plan.due) != row["requested"]:
                row.update(status="Time offered", offered=iso(plan.due))
            else:
                check(action == "approve" or row["offered"] == iso(plan.due))
                self.bookings[uid] = ScheduledOrder(uid, plan.due, plan, f'{row["qty"]} × {row["product"]}',
                                                     durations=recipe(row))
                row.update(status="Confirmed", plan=shown)
        elif action == "advance":
            check(state in STAGES[:-1])
            row["status"] = STAGES[STAGES.index(state)+1]
            if row["status"] == "Delivered":
                self.bookings[uid] = replace(self.bookings[uid], status=OrderStatus.DELIVERED)
        elif action in ("ack", "call", "resolve"):
            check(row.get("followup") == ("call" if action == "resolve" else "pending"))
            row["followup"] = {"ack":"acknowledged","call":"call","resolve":"resolved"}[action]
        else:
            raise ValueError("Unknown action.")
        row["rev"] += 1
        row["history"].append({"call":"Customer requested a call", "resolve":"Follow-up completed",
                              "ack":"Customer acknowledged the new time"}.get(action, row["status"]))

    def schedule(self, day):
        orders, slots = [], []
        for order in self.bookings.values():
            if not iso(order.plan.due).startswith(day):
                continue
            item = ticket(order)
            item["steps"] = [dict(step=k, **v) for k,v in item["schedule"].items()]
            orders.append(item)
        for (resource, slot), owner in self.calendar().occupied.items():
            if not iso(slot).startswith(day):
                continue
            order = self.bookings.get(owner)
            step = next(b.step.value for b in order.plan.blocks() if b.resource == resource
                        and b.start <= slot < b.end) if order else "outage"
            slots.append(dict(resource=resource, time=slot.strftime("%H:%M"), start=iso(slot),
                              end=iso(slot+SLOT_DELTA), kind="order" if order else "outage",
                              owner=owner, step=step))
        return dict(date=day, orders=orders, slots=slots)

    def outage(self, data, now):
        outage = Outage(Resource(data["resource"]), datetime.fromisoformat(data["start"]),
                        datetime.fromisoformat(data["end"]), str(uuid4()))
        check(outage.start < outage.end and outage.start.date() == outage.end.date())
        orders = [o for o in self.bookings.values() if o.plan.due.date() == outage.start.date()]
        plan = plan_recovery(orders, outage, now, self.outages)
        uid = str(uuid4())
        changes = [dict(order_id=c.order_id, promised_due=iso(c.promised_due), outcome=c.outcome,
                        old_schedule=blocks(c.old_plan), new_due=iso(c.new_plan.due) if c.new_plan else None,
                        new_schedule=blocks(c.new_plan) if c.new_plan else None,
                        reason=c.reason, draft_message=c.draft_message) for c in plan.changes]
        response = dict(plan_id=uid, status="Proposed", created_at=iso(now), can_apply=True,
                        outage=dict(**data,outage_id=outage.outage_id), changes=changes,
                        blocked_slots=[dict(resource=r,start=iso(t)) for r,t in plan.blocked_slots],
                        unaffected_order_ids=plan.unaffected_order_ids)
        self.preview = (uid,plan,response)
        return response

    def approve(self, uid, now):
        check(self.preview and uid == self.preview[0], "Preview a fresh plan before approving.")
        _, plan, response = self.preview
        for change in plan.changes:
            key, new = change.order_id, change.new_plan
            if new:
                self.bookings[key] = replace(self.bookings[key], plan=new, promised_due=new.due)
            else:
                del self.bookings[key]
            row = self.rows.get(key)
            if not row:
                continue
            if new:
                row["plan"] = describe(row, new, recipe(row), "Recovery approved")
                if new.due != change.promised_due:
                    row["followup"] = "pending"
            else:
                row.update(status="Unfulfillable", plan=None, followup=None)
            row["rev"] += 1
            row["history"].append("Recovery approved · " + (new.due.strftime("%H:%M IST") if new else "No slot"))
        self.outages.append(plan.outage)
        self.preview = None
        return dict(response, status="Approved", approved_at=iso(now))

    def request(self, path, data, now):
        if path == "/desk":
            return self.desk(data, now)
        if path == "/winter":
            return self.winter.execute(data, client=self)
        if path.startswith("/schedule?date="):
            return self.schedule(path.split("=")[1])
        if path == "/disruptions":
            return self.outage(data, now)
        if re.fullmatch(r"/disruptions/[a-f0-9-]+/approve", path):
            return self.approve(path.split("/")[2], now)
        if path == "/parse-order":
            return parse_order_text(data["text"], now).to_dict()
        if path == "/orders":
            req = OrderRequest(str(uuid4()), data["product"])
            due = datetime.fromisoformat(data["due"])
            cal = self.calendar()
            result = schedule(req, due, now, cal)
            if not result.plan:
                alt = next_slot(req, due, now, cal)
                return dict(error="SLOT_CONFLICT",reason=result.reason,
                            next_slot=dict(due=iso(alt.due),schedule=blocks(alt)) if alt else None)
            order = ScheduledOrder(req.order_id, due, result.plan, req.product)
            self.bookings[req.order_id] = order
            self.preview = None
            return dict(ticket(order), idempotent_replay=False)
        raise ValueError("Unavailable in the practice kitchen.")


kitchen = Kitchen()


def dispatch(path, body):
    try:
        data = kitchen.request(path, json.loads(body), datetime.now(IST))
        status = 409 if data.get("error") else 200
    except ValueError as exc:
        status, data = 409, {"message":str(exc)}
    return json.dumps(dict(status=status, data=data))
