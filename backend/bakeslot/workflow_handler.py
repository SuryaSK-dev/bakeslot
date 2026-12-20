"""Passcode-protected demo desk. The existing ORDER and DAY records own capacity."""
import json
from .promise import notice
from .intake import draft
import os
import time
from dataclasses import asdict
from datetime import datetime, timedelta
from uuid import UUID

import boto3
from botocore.exceptions import ClientError

from bakeslot.batches import STAGES, check, describe, intake, find_plan, recipe
from bakeslot.http_utils import json_response, lower_headers, parse_json_body, verify_passcode
from bakeslot.models import IST, StepDurations
from bakeslot.recovery import _deserialize_plan, _query_all
from bakeslot.reservations import _build_transact_items, load_calendar_for_days

STALE = "The kitchen changed. Refresh the order and review the new plan."
_client = None


def order_key(uid):
    return {"PK": {"S": "ORDER#" + uid}, "SK": {"S": "META"}}


def desk_key(uid):
    return {"PK": {"S": "DESK"}, "SK": {"S": uid}}


def write_row(table, row, prior=None):
    item = dict(desk_key(row["id"]), body={"S": json.dumps(row)}, rev={"N": str(row["rev"])})
    put = dict(TableName=table, Item=item, ConditionExpression="attribute_not_exists(PK)")
    if prior is not None:
        put.update(ConditionExpression="rev = :old", ExpressionAttributeValues={":old": {"N": str(prior)}})
    return {"Put": put}


def booking(table, row, plan, now):
    # The DESK revision guard replaces the legacy endpoint's idempotency record.
    durations = recipe(row)
    writes = _build_transact_items(table, row["id"], row["id"],
                                  f'{row["qty"]} × {row["product"]}', row["note"] or None,
                                  datetime.fromisoformat(row["requested"]), plan, now)
    writes[0]["Put"]["Item"]["durations"] = {"S": json.dumps(asdict(durations))}
    return [writes[0], *writes[2:]]


def hydrate(row, item):
    """Read approved recovery changes directly from the authoritative order."""
    row["version"] = int(item["version"]["N"])
    if item["status"]["S"] == "Unfulfillable":
        row.update(status="Unfulfillable", plan=None)
        row["history"].append("Disruption · No replacement time available. Contact the bakery.")
        return
    durations = StepDurations(**json.loads(item["durations"]["S"]))
    plan = _deserialize_plan(item["due"]["S"], json.loads(item["schedule"]["S"]), durations.cool)
    row["plan"] = describe(row, plan, durations, "Reserved")
    if item.get("recovered", {}).get("BOOL") and plan.due.isoformat() != row.get("offered", row["requested"]):
        row["followup"] = row.get("answer", "pending") if row.get("answered_due") == plan.due.isoformat() else "pending"
        row["history"].append("Recovery approved · Updated delivery " + item["due"]["S"][:16].replace("T", " ") + " IST")


def run(client, table, data, now):
    action = data["action"]
    owner = str(UUID(data["owner"]))
    baker = data.get("view") == "baker"
    calendars = {}

    def candidate(row, evidence=None):
        day = datetime.fromisoformat(row["requested"]).date()
        if day not in calendars:
            calendars[day] = load_calendar_for_days(client, table, [day, day + timedelta(days=1)])
        schedule, reason = find_plan(row, calendars[day], now, evidence)
        return schedule, describe(row, schedule, recipe(row), reason) if schedule else None

    if action != "list":
        uid = str(UUID(data["id"]))
        previous = client.get_item(TableName=table, Key=desk_key(uid), ConsistentRead=True).get("Item")
        row = json.loads(previous["body"]["S"]) if previous else None
        if action == "submit":
            new = intake(data, now)
            if row:
                check(all(row[k] == v for k, v in new.items() if k not in ("status", "history")),
                      "That request was already submitted with different details.")
            else:
                new.update(rev=1, created=now.isoformat())
                client.put_item(**write_row(table, new)["Put"])
        else:
            check(row and row["status"] == data["status"] and row["rev"] == data["rev"], STALE)
            state = row["status"]
            changes = []
            if action in ("ack", "call"):
                check(not baker and row["owner"] == owner and state in STAGES[:-1])
                saved = client.get_item(TableName=table, Key=order_key(uid), ConsistentRead=True)["Item"]
                check(saved.get("recovered",{}).get("BOOL") and saved["status"]["S"]=="Confirmed", STALE)
                check(int(saved["version"]["N"]) == data["version"] and saved["due"]["S"] == data["plan"]["due"], STALE)
                check(row.get("answered_due") != saved["due"]["S"] and
                      saved["due"]["S"] != row.get("offered",row["requested"]), STALE)
                row.update(answer=action, answered_due=saved["due"]["S"])
                changes.append({"ConditionCheck":dict(TableName=table,Key=order_key(uid),
                    ConditionExpression="version = :v",ExpressionAttributeValues={":v":saved["version"]})})
            elif action == "resolve":
                check(baker and row.get("answer")=="call" and state in STAGES[:-1])
                changes.append({"ConditionCheck":dict(TableName=table,Key=order_key(uid),
                    ConditionExpression="version = :v AND due = :d",
                    ExpressionAttributeValues={":v":{"N":str(int(data["version"]))},":d":{"S":row["answered_due"]}})})
                row["answer"]="resolved"
            elif action == "decline":
                check((state == "Review" and baker) or
                      (state == "Time offered" and not baker and row["owner"] == owner))
                row["status"] = "Declined"
            elif action in ("approve", "accept"):
                check((action == "approve" and baker and state == "Review") or
                      (action == "accept" and not baker and state == "Time offered" and row["owner"] == owner))
                schedule, plan = candidate(row)
                check(plan and plan == data["plan"], STALE)
                if action == "approve" and plan["due"] != row["requested"]:
                    row.update(status="Time offered", offered=plan["due"])
                else:
                    check(action == "approve" or row["offered"] == plan["due"], STALE)
                    changes = booking(table, row, schedule, now)
                    row["status"] = "Confirmed"
            elif action == "advance":
                check(baker and state in STAGES[:-1])
                row["status"] = STAGES[STAGES.index(state)+1]
                status = "Delivered" if row["status"] == "Delivered" else "Confirmed"
                changes.append({"Update": {
                    "TableName": table, "Key": order_key(uid),
                    "ConditionExpression": "version = :v AND #s = :confirmed",
                    "UpdateExpression": "SET version = version + :one, #s = :s",
                    "ExpressionAttributeNames": {"#s": "status"},
                    "ExpressionAttributeValues": {":v": {"N": str(int(data["version"]))},
                                                  ":one": {"N": "1"}, ":s": {"S": status},
                                                  ":confirmed": {"S": "Confirmed"}},
                }})
            else:
                raise ValueError("Unknown action")
            row["history"].append({"ack":"Customer acknowledged the new time","call":"Customer requested a call",
                                   "resolve":"Baker confirmed follow-up"}.get(action,row["status"]))
            row["rev"] += 1
            changes.append(write_row(table, row, row["rev"]-1))
            client.transact_write_items(TransactItems=changes)
            calendars.clear()

    items = _query_all(client, TableName=table, ConsistentRead=True,
                       KeyConditionExpression="PK = :pk", ExpressionAttributeValues={":pk": {"S": "DESK"}})
    rows = [json.loads(i["body"]["S"]) for i in items]
    rows = [r for r in rows if baker or r["owner"] == owner]
    confirmed = {r["id"]: r for r in rows if r["status"] in STAGES}
    ids = list(confirmed)
    for start in range(0, len(ids), 100):
        keys = [order_key(uid) for uid in ids[start:start+100]]
        pending = {table: {"Keys": keys, "ConsistentRead": True}}
        orders = []
        for attempt in range(4):
            if attempt:
                time.sleep(0.04 * 2**(attempt-1))
            result = client.batch_get_item(RequestItems=pending)
            orders.extend(result["Responses"].get(table, []))
            pending = result.get("UnprocessedKeys")
            if not pending:
                break
        check(len(orders) == len(keys), STALE)
        for item in orders:
            hydrate(confirmed[item["order_id"]["S"]], item)
    for row in rows:
        if row["status"] in ("Review", "Time offered"):
            evidence = {}
            _, plan = candidate(row, evidence)
            if row["status"] == "Time offered" and (not plan or plan["due"] != row["offered"]):
                row.update(status="Review", rev=row["rev"]+1)
                row["history"].append("Capacity changed. Returned to the bakery for review.")
                client.put_item(**write_row(table, row, row["rev"]-1)["Put"])
            row["plan"] = plan
            if baker:
                row["evidence"] = evidence
        if baker and (issue := notice(row,now)):
            row["attention"] = issue
        row.pop("owner")
    return sorted(rows, key=lambda r: r["created"], reverse=True)


def lambda_handler(event, context=None, *, client=None, now_fn=None):
    global _client
    headers = lower_headers(event)
    auth = verify_passcode(headers, customer=True)
    if auth:
        return auth
    winter = event.get("routeKey") == "POST /winter" or event.get("rawPath") == "/winter"
    data, error = parse_json_body(event, 24000 if winter else 4096)
    if error:
        return error
    if os.getenv("IDENTITY_POOL"):
        if not winter and data.get("action")=="session":
            return json_response(200,{"staff":headers["verified-staff"]=="yes"})
        data["owner"] = headers["verified-sub"]
        if headers["verified-staff"] != "yes" and (winter or data.get("view")=="baker"):
            return json_response(403, {"message":"Staff access required."})
    if client is None:
        if _client is None:
            _client = boto3.client("dynamodb")
        client = _client
    try:
        if not winter and data.get("action") == "draft":
            return json_response(200,draft(data,now_fn() if now_fn else datetime.now(IST)))
        if winter:
            from winter import cloud_run
            response = json_response(200, cloud_run(client, os.environ["TABLE_NAME"], data))
            response["headers"]["Cache-Control"] = "no-store"
            return response
        rows = run(client, os.environ["TABLE_NAME"], data, now_fn() if now_fn else datetime.now(IST))
        response = json_response(200, {"orders": rows})
        response["headers"]["Cache-Control"] = "no-store"
        return response
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("TransactionCanceledException", "ConditionalCheckFailedException"):
            return json_response(409, {"message": STALE})
        return json_response(503, {"message": "Kitchen storage unavailable. Retry shortly."})
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        return json_response(409, {"message": str(exc) if type(exc) is ValueError else "Review the request fields."})
