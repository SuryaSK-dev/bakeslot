"""Single-machine bakery prototype. Keep this server on loopback."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


from bakeslot.models import IST, Resource, SlotCalendar, iter_slots
from bakeslot.batches import STAGES, check, intake, propose

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "workflow.sqlite"


def calendar_for(rows):
    calendar = SlotCalendar()
    for row in rows:
        if row["status"] in STAGES:
            for step in row["plan"]["steps"]:
                if step["resource"]:
                    for slot in iter_slots(datetime.fromisoformat(step["start"]), datetime.fromisoformat(step["end"])):
                        calendar.occupied[Resource(step["resource"]), slot] = row["id"]
    return calendar


def watch_offers(conn, rows, calendar, now):
    """Revisit outstanding offers on a commit, without changing confirmed promises."""
    for row in rows:
        if row["status"] != "Time offered":
            continue
        plan = propose(row, calendar, now)
        if plan and plan["due"] == row["plan"]["due"]:
            row["plan"] = plan
        else:
            row.pop("plan")
            row["status"] = "Review"
            row["history"].append("Capacity changed. Planner returned the offer for review")
        conn.execute("UPDATE orders SET body=? WHERE id=?", (json.dumps(row), row["id"]))


def handle(data, db=DB, now=None):
    now = now or datetime.now(IST)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("CREATE TABLE IF NOT EXISTS orders (id TEXT PRIMARY KEY, body TEXT)")
        conn.execute("BEGIN IMMEDIATE")
        rows = [json.loads(r[0]) for r in conn.execute("SELECT body FROM orders ORDER BY rowid DESC")]
        calendar = calendar_for(rows)
        action = data["action"]
        if action == "submit":
            new = intake(data, now)
            existing = next((r for r in rows if r["id"] == new["id"]), None)
            if existing:
                check(all(existing[k] == v for k,v in new.items() if k not in ("status","history")),
                      "Request already used. Refresh before placing another order.")
            else:
                rows.insert(0, new)
                conn.execute("INSERT INTO orders VALUES (?,?)", (new["id"], json.dumps(new)))
        elif action != "list":
            row = next((r for r in rows if r["id"] == data["id"]), None)
            stale = "The order or kitchen changed. Review the latest plan and try again."
            check(row and row["status"] == data["status"], stale)
            state = row["status"]
            if action == "decline":
                check(state in ("Review", "Time offered"))
                if state == "Time offered":
                    check(row["owner"] == data["owner"])
                row["status"] = "Declined"
            elif action in ("approve", "accept"):
                check((state,action) in (("Review","approve"), ("Time offered","accept")))
                plan = propose(row, calendar, now)
                if action == "accept":
                    check(row["owner"] == data["owner"])
                if action == "accept" and (not plan or plan["due"] != row["plan"]["due"]):
                    row["status"] = "Review"
                    row.pop("plan")
                    row["history"].append("Offer expired. Returned to baker for review")
                else:
                    check(plan and plan == data["plan"], stale)
                    row["plan"] = plan
                    row["status"] = ("Time offered" if action == "approve" and
                                     plan["due"] != row["requested"] else "Confirmed")
            elif action == "advance":
                check(state in STAGES[:-1])
                row["status"] = STAGES[STAGES.index(state)+1]
            else:
                raise ValueError("Unknown action")
            if row["status"] != "Review":
                row["history"].append(row["status"])
            conn.execute("UPDATE orders SET body=? WHERE id=?", (json.dumps(row), row["id"]))
            calendar = calendar_for(rows)
            if row["status"] == "Confirmed":
                watch_offers(conn, rows, calendar, now)
        if data.get("view") != "baker":
            rows = [r for r in rows if r["owner"] == data["owner"]]
        for row in rows:
            row.pop("owner")
            if row["status"] == "Review":
                row["plan"] = propose(row, calendar, now)
        return rows


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT / "frontend/dist-local", **kwargs)

    def do_GET(self):
        if self.path == "/":
            self.path = "/workflow.html"
        super().do_GET()

    def do_POST(self):
        if self.path != "/desk" or self.headers.get("Content-Type") != "application/json":
            return self.send_error(400)
        try:
            length = int(self.headers["Content-Length"])
            check(0 < length <= 16384)
            body = json.loads(self.rfile.read(length))
            check(isinstance(body, dict))
            result, code = handle(body), 200
        except (ValueError, KeyError, AttributeError, TypeError) as exc:
            result, code = {"error": str(exc) if type(exc) is ValueError else "Check the request fields."}, 409
        payload = json.dumps(result).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 5292), Handler).serve_forever()
