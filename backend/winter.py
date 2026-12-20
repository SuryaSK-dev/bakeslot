"""One-day planning sandbox. All times are IST quarter-hours since midnight."""
from collections import OrderedDict
from datetime import date
from random import Random
from time import perf_counter
from uuid import uuid4

from bakeslot.batches import MENU, check
from bakeslot.schedule_handler import get_schedule_for_date

WEATHER = {"Clear": 0, "Festival traffic": 1, "Dense fog": 2, "Snow disruption": 3}
POLICIES = ["Protect promises", "Serve more orders", "Reduce delays"]
CLOSE = 84


def integer(value, low, high):
    check(type(value) is int and low <= value <= high, f"Expected a number from {low} to {high}.")
    return value


def order(product, qty, due, name, separate=False):
    check(product in MENU and type(name) is str and 0 < len(name.strip()) <= 60)
    price, capacity = MENU[product]
    qty = integer(qty, 1, capacity * 6)
    return dict(product=product, qty=qty, due=integer(due, 38, CLOSE), name=name,
                value=price*qty, trays=(qty+capacity-1)//capacity, separate=bool(separate))


def generate(count, seed):
    rng = Random(seed)
    result = []
    for i in range(count):
        product = rng.choices(list(MENU), weights=[5, 3, 1])[0]
        qty = 1 if product == "Chocolate cake" else rng.choice([4, 6, 6, 8, 12, 18])
        due = rng.choice([51, 54, 58, 64, 66, 68, 70, 72, 72, 72, 74, 76, 78])
        result.append(order(product, qty, due, f"Guest {i+1:02}"))
    return result


def from_day(client, table, day):
    data = get_schedule_for_date(client, table, date.fromisoformat(day))
    rows = []
    for entry in data["orders"]:
        if entry["status"] not in ("Confirmed", "AtRisk"):
            continue
        raw = entry["product"]
        prefix, sep, product = raw.partition(" × ")
        qty = int(prefix) if sep else 1
        if not sep:
            product = raw
        # Legacy single cakes all use the same recipe duration. Keep their description.
        legacy = product not in MENU
        due = entry["due"][11:16]
        item = order("Chocolate cake" if legacy else product, qty,
                     int(due[:2])*4 + int(due[3:])//15, f"Booking {len(rows)+1:02}",
                     legacy or bool(entry.get("customisation")))
        if legacy:
            item.update(product=product, value=0)
        rows.append(item)
    check(rows, "No active bookings on this date. Choose another day or book from the inbox first.")
    check(len(rows) <= 60, "Select a day with up to 60 active bookings.")
    return rows


def groups(orders, merge):
    batches = []
    for item in orders:
        candidates = []
        if merge and not item["separate"] and item["product"].endswith("cupcakes"):
            for batch in batches:
                if (batch[0]["product"] == item["product"] and not batch[0]["separate"]
                        and sum(o["qty"] for o in batch)+item["qty"] <= 12
                        and max(abs(o["due"]-item["due"]) for o in batch) <= 4):
                    candidates.append(batch)
        if candidates:
            max(candidates, key=lambda b: sum(o["qty"] for o in b)).append(item)
        else:
            batches.append([item])
    return batches


def mask(start, end):
    return ((1 << (end-start))-1) << start


class Kitchen:
    def __init__(self, config, incident=None):
        self.busy = {f"{kind} {i+1}": 0 for kind in ("Baker","Oven","Rider")
                     for i in range(config[kind])}
        self.tasks = []
        self.weather = WEATHER[incident["weather"]] if incident else 0
        if incident and incident["unit"]:
            check(incident["unit"] in self.busy)
            self.add(incident["unit"], incident["start"], incident["end"], "Outage", [])

    def add(self, unit, start, end, label, ids):
        if unit:
            span = mask(start, end)
            assert not self.busy[unit] & span
            self.busy[unit] |= span
        self.tasks.append(dict(unit=unit, start=start, end=end, label=label, ids=ids))

    def latest(self, kind, end, length, earliest, label, ids):
        for finish in range(end, earliest+length-1, -1):
            start = finish-length
            span = mask(start,finish)
            for unit, used in self.busy.items():
                if unit.startswith(kind) and not used & span:
                    self.add(unit,start,finish,label,ids)
                    return start
        return None

    def attempt(self, batch, slip, targets):
        # Each stop retains its own rider and finishing block even on shared trays.
        ready_by = CLOSE
        for item in sorted(batch, key=lambda o: targets[o["id"]], reverse=True):
            ids = [item["id"]]
            cake = not item["product"].endswith("cupcakes")
            earliest = targets[item["id"]]
            depart = None
            for due in range(min(CLOSE, earliest+slip), earliest-1, -1):
                length = 2+self.weather
                depart = self.latest("Rider", due, length, max(36,due-length), "Ride", ids)
                if depart is not None:
                    break
            if depart is None:
                return False
            length = item["trays"]*(3 if cake else 1)
            finish = self.latest("Baker",depart,length,max(24,depart-8-length),"Decorate",ids)
            if finish is None:
                return False
            ready_by = min(ready_by, finish)
        trays = batch[0]["trays"]
        cool = 4 if cake else 2
        length = trays*(3 if cake else 2)
        members = [o["id"] for o in batch]
        bake = self.latest("Oven", ready_by-cool, length, 24, "Bake", members)
        if bake is None or self.latest("Baker", bake, trays+1, 24, "Prep", members) is None:
            return False
        self.add(None,bake+length,bake+length+cool,"Cool",members)
        return True

    def place(self, batch, targets, exact=False):
        # Copy only resource masks. Failed attempts leave no orphaned claims.
        baseline, n = self.busy.copy(), len(self.tasks)
        for slip in range(1 if exact else CLOSE-min(targets[o["id"]] for o in batch)+1):
            if self.attempt(batch,slip,targets):
                return True
            self.busy = baseline.copy()
            del self.tasks[n:]
        if not exact and len(batch)>1:
            for item in batch:
                self.place([item],targets)
        return False


def summarize(orders, tasks, targets):
    arrivals = {t["ids"][0]:t["end"] for t in tasks if t["label"]=="Ride"}
    oven = [t for t in tasks if t["label"]=="Bake"]
    delays = [arrivals[i]-targets[i] for i in arrivals]
    return dict(tasks=sorted(tasks,key=lambda t:t["start"]), arrivals=arrivals,
                served=len(arrivals), missed=len(orders)-len(arrivals),
                kept=delays.count(0), delayed=sum(x>0 for x in delays),
                delay=sum(delays)*15, worst=max(delays,default=0)*15,
                oven=sum(t["end"]-t["start"] for t in oven)*15,
                shared=sum(len(t["ids"])>1 for t in oven),
                saved=sum((len(t["ids"])-1)*30 for t in oven),
                value=sum(o["value"] for o in orders if o["id"] in arrivals))


def schedule(config, orders, mode, targets, incident=None, original=None, merge=True):
    start = perf_counter()
    kitchen = Kitchen(config,incident)
    waiting = list(orders)
    if mode == POLICIES[0] and original:
        # Retain whole compatible groups whose resource assignments are still safe.
        unsafe = set()
        for t in original["tasks"]:
            if ((t["label"]=="Ride" and kitchen.weather) or
                    (t["unit"] and kitchen.busy[t["unit"]] & mask(t["start"],t["end"]))):
                unsafe.update(t["ids"])
        for t in original["tasks"]:
            if t["label"]=="Bake" and unsafe.intersection(t["ids"]):
                unsafe.update(t["ids"])
        frozen = set(original["arrivals"])-unsafe
        for task in original["tasks"]:
            if frozen.intersection(task["ids"]):
                kitchen.add(**task)
        waiting = [o for o in orders if o["id"] not in frozen]
    if mode != "Arrival order":
        waiting.sort(key=lambda o:targets[o["id"]])
    queue = groups(waiting,merge)
    if mode==POLICIES[1]:
        queue.sort(key=lambda b: ((b[0]["trays"]*(1 if b[0]["product"].endswith("cupcakes") else 2))/len(b),
                                  min(targets[o["id"]] for o in b)))
    elif mode==POLICIES[2]:
        # Reduce queueing by allocating scarce late delivery windows first.
        queue.sort(key=lambda b:max(targets[o["id"]] for o in b),reverse=True)
    if mode in ("Tray sharing", POLICIES[0]):
        # Reserve exact commitments before searching for later alternatives.
        queue = [batch for batch in queue if not kitchen.place(batch,targets,exact=True)]
    for batch in queue:
        kitchen.place(batch,targets)
    result = summarize(orders,kitchen.tasks,targets)
    result.update(mode=mode, runtime=round((perf_counter()-start)*1000,2))
    return result


def rank(plan, policy):
    lost = plan["missed"]
    if policy==POLICIES[0]:
        return (-plan["kept"],lost,plan["delay"])
    if policy==POLICIES[1]:
        return (lost, -plan["kept"],plan["delay"])
    return (lost,plan["delay"],plan["worst"])


def create(config, orders):
    check(1 <= len(orders) <= 60)
    for i,o in enumerate(orders):
        o["id"] = f"B{i+1:02}"
    targets = {o["id"]:o["due"] for o in orders}
    baseline = schedule(config,orders,"Arrival order",targets,merge=False)
    separate = schedule(config,orders,"Deadline first",targets,merge=False)
    merged = schedule(config,orders,"Tray sharing",targets)
    winner = min([merged,separate,baseline],key=lambda p:(rank(p,POLICIES[1]),p["oven"]))
    return dict(id=str(uuid4()),rev=1,config=config,orders=orders,baseline=baseline,
                separate=separate,merged=merged,original=winner,active=winner,options=[],
                incident=None,approved=False,choice=None)


class WinterService:
    """Bounded in-memory sessions for the single-threaded review gateway."""
    def __init__(self):
        self.sessions = OrderedDict()

    def execute(self, body, client=None, table=None):
        action = body["action"]
        if action=="create":
            conf = body["config"]
            config = {k:integer(conf[k],1,4) for k in ("Baker","Oven","Rider")}
            config["seed"] = integer(conf["seed"],1,99999)
            config["day"] = date.fromisoformat(conf["day"]).isoformat()
            config["count"] = integer(conf.get("count",50),1,60)
            source = conf["source"]
            check(source in ("Generated","Bookings","Manual"))
            config["source"] = source
            if source=="Bookings":
                orders = from_day(client,table,config["day"])
            elif source=="Generated":
                orders = generate(integer(conf["count"],1,60),config["seed"])
            else:
                orders = []
            for item in body.get("extra",[]):
                orders.append(order(item["product"],item["qty"],item["due"],item["name"],item["separate"]))
            run = create(config, orders)
            run["extraCount"] = len(body.get("extra",[]))
            self.sessions[run["id"]]=run
            if len(self.sessions)>24:
                self.sessions.popitem(last=False)
            return run
        run = self.sessions.get(body["id"])
        check(run, "Run expired. Start a new comparison.")
        if action=="read":
            return run
        check(body["rev"]==run["rev"],"This plan changed. Reload before approving.")
        check(not run["approved"],"Start a new run to change an approved plan.")
        if action=="select":
            choice=body["choice"]
            check(choice in ("baseline","separate","merged"))
            run.update(original=run[choice],active=run[choice],incident=None,options=[],choice=None)
        elif action=="preview":
            raw=body["incident"]
            start=integer(raw["start"],24,83)
            incident=dict(start=start,end=integer(raw["end"],start+1,84),
                          unit=raw["unit"],weather=raw["weather"],priority=raw["priority"])
            check(incident["weather"] in WEATHER and incident["priority"] in POLICIES)
            check(incident["unit"] or WEATHER[incident["weather"]], "Choose an outage or a winter delay.")
            original=run["original"]
            committed=[o for o in run["orders"] if o["id"] in original["arrivals"]]
            check(committed,"No booked deliveries to recover.")
            options=[schedule(run["config"],committed,p,original["arrivals"],incident,original)
                     for p in POLICIES]
            best=min(range(len(options)),key=lambda i:rank(options[i],incident["priority"]))
            run.update(options=options,incident=incident,choice=best)
        elif action=="approve":
            choice=integer(body["choice"],0,2)
            check(len(run["options"])==3,"Preview recovery first.")
            run.update(active=run["options"][choice],approved=True,selected=choice)
        else:
            raise ValueError("Unknown action.")
        run["rev"]+=1
        return run


def cloud_run(client, table, data):
    """Persist a compressed sandbox plan across Lambda instances, isolated from DAY and ORDER."""
    import json
    import zlib
    from uuid import UUID

    service = WinterService()
    creating = data["action"] == "create"
    if not creating:
        uid = str(UUID(data["id"]))
        key = {"PK": {"S": "WINTER#" + uid}, "SK": {"S": "META"}}
        item = client.get_item(TableName=table, Key=key, ConsistentRead=True).get("Item")
        check(item, "Run expired. Start another comparison.")
        service.sessions[uid] = json.loads(zlib.decompress(item["payload"]["B"]))
    result = service.execute(data, client, table)
    if data["action"] != "read":
        item = {"PK": {"S": "WINTER#" + result["id"]}, "SK": {"S": "META"},
                "rev": {"N": str(result["rev"])},
                "payload": {"B": zlib.compress(json.dumps(result).encode())}}
        guard = dict(ConditionExpression="attribute_not_exists(PK)") if creating else dict(
            ConditionExpression="rev = :old", ExpressionAttributeValues={":old": {"N": str(result["rev"]-1)}})
        client.put_item(TableName=table, Item=item, **guard)
    return result
