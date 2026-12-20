import json
from uuid import uuid4

from bakeslot.workflow_handler import lambda_handler
from test_recovery_api import (ddb_client, _headers, ist, recovery_handler, schedule_handler,
                               _book_order)


def invoke(client, action, row=None, code=200, **kw):
    data = {"action": action, "view": "baker", "owner": str(uuid4()), **kw}
    if row:
        data.update({k: row[k] for k in ("id","rev","plan","status","version") if k in row})
    response = lambda_handler({"headers": _headers(), "body": json.dumps(data)},
                              client=client, now_fn=lambda: ist(9,0))
    assert response["statusCode"] == code, response
    return json.loads(response["body"]).get("orders", [])


def request(qty=24):
    return dict(id=str(uuid4()), owner=str(uuid4()), product="Cocoa cupcakes",
                name="Office", address="Hall", qty=qty, note="Pack separately", due="2026-12-24T18:00")


def outage(client, resource="RIDER", start="17:30", end="18:00"):
    response = recovery_handler({"headers": _headers(), "body": json.dumps({
        "resource":resource, "start":"2026-12-24T"+start+"+05:30",
        "end":"2026-12-24T"+end+"+05:30"})}, client=client, now_fn=lambda: ist(9,0))
    assert response["statusCode"] == 201, response
    return json.loads(response["body"])


def apply(client, plan, code=200):
    result = recovery_handler({"headers":_headers(), "pathParameters":{"id":plan["plan_id"]},
                               "routeKey":"POST /disruptions/{id}/approve"},
                              client=client,now_fn=lambda:ist(9,0))
    assert result["statusCode"] == code, result


def test_recovery_roundtrip(ddb_client):
    c = ddb_client
    data = request()
    row, = invoke(c,"submit",**data)
    assert invoke(c,"submit",**data) == [row]
    assert invoke(c,"list",view="customer") == []
    booked, = invoke(c,"approve",row)
    invoke(c,"approve",row,code=409)
    response = schedule_handler({"headers":_headers(),"queryStringParameters":{"date":"2026-12-24"}},client=c)
    assert json.loads(response["body"])["orders"][0]["order_id"] == row["id"]
    plan = outage(c)
    assert plan["changes"][0]["new_due"][11:16] == "18:30"
    assert invoke(c,"list") == [booked]
    apply(c,plan)
    apply(c,plan,409)
    invoke(c,"advance",booked,code=409)
    updated, = invoke(c,"list",view="customer",owner=data["owner"])
    assert updated["plan"]["due"][11:16] == "18:30"
    assert [s["label"] for s in updated["plan"]["steps"]].count("Tray 2") == 1
    assert "Recovery approved" in updated["history"][-1]
    assert updated["version"] == 2
    for stage in ["In production","Packed","Out for delivery","Delivered"]:
        updated, = invoke(c,"advance",updated)
        assert updated["status"] == stage


def test_legacy_conflict_and_customer_acceptance(ddb_client):
    c = ddb_client
    _book_order(c,due=ist(18,0),now=ist(9,0),idem_key="legacy")
    data = request(12)
    pending, = invoke(c,"submit",**data)
    evidence = pending["evidence"]
    assert "17:30" in evidence["reason"]
    assert [s["state"] for s in evidence["checks"]] == ["Blocked", "Unchecked", "Unchecked", "Unchecked"]
    assert evidence["cooling"] == 30
    assert "evidence" not in invoke(c, "list", view="customer", owner=data["owner"])[0]
    offer, = invoke(c,"approve",pending)
    assert offer["status"] == "Time offered"
    invoke(c,"accept",offer,view="customer",code=409)
    confirmed, = invoke(c,"accept",offer,view="customer",owner=data["owner"])
    assert confirmed["status"] == "Confirmed"
    assert confirmed["plan"]["due"][11:16] == "18:30"


def test_oven_and_stale_approval(ddb_client):
    c = ddb_client
    pending, = invoke(c,"submit",**request(36))
    booked, = invoke(c,"approve",pending)
    plan = outage(c,"OVEN","15:00","16:30")
    assert plan["changes"][0]["new_schedule"]["bake"]["end"][11:16] <= "15:00"
    invoke(c,"advance",booked)
    apply(c,plan,409)
    apply(c,outage(c,"OVEN","15:00","16:30"))
    row, = invoke(c,"list")
    assert len([s for s in row["plan"]["steps"] if s["resource"]=="OVEN"]) == 3


def test_requires_passcode(ddb_client):
    assert lambda_handler({},client=ddb_client)["statusCode"] == 401


def test_cloud_winter(ddb_client):
    from bakeslot.workflow_handler import lambda_handler
    def post(**data):
        result = lambda_handler({"headers": _headers(), "rawPath": "/winter",
                                 "body": json.dumps(data)}, client=ddb_client)
        assert result["statusCode"] == 200, result
        return json.loads(result["body"])
    r = post(action="create", config=dict(day="2026-12-24", source="Generated", seed=24,
                                           count=50, Baker=3, Oven=2, Rider=3))
    uid = r["id"]
    p = post(action="preview", id=uid, rev=1, incident=dict(unit="Oven 1", start=56,
             end=68, weather="Dense fog", priority="Protect promises"))
    post(action="approve", id=uid, rev=2, choice=p["choice"])
    assert post(action="read", id=uid)["approved"]
    assert ddb_client.scan(TableName="bakeslot-test-table")["Count"] == 1
