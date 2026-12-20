from unittest.mock import Mock
import json
import pytest

from test_desk_api import request, invoke, outage, apply, ddb_client, ist
from bakeslot.promise import sweep
from bakeslot.workflow_handler import lambda_handler
from bakeslot.intake import draft
import os


def test_followup(ddb_client):
    c = ddb_client
    data = request()
    row, = invoke(c,"submit",**data)
    booked, = invoke(c,"approve",row)
    apply(c,outage(c))
    moved, = invoke(c,"list")
    assert moved["followup"] == "pending"
    invoke(c,"call",booked,view="customer",owner=data["owner"],code=409)
    invoke(c,"ack",moved,view="customer",code=409)
    updated, = invoke(c,"call",moved,view="customer",owner=data["owner"])
    assert updated["followup"] == "call"
    messages = []
    def check():
        return sweep(c,os.environ["TABLE_NAME"],ist(9,0),messages.append)
    assert check()["sent"] == 1 and check()["sent"] == 0
    assert messages == ["Call requested"]
    done, = invoke(c,"resolve",updated)
    assert done["followup"] == "resolved"
    assert check()["open"] == 0


def test_watch(ddb_client):
    invoke(ddb_client,"submit",**request())
    for minute, expected in [(14,0),(15,1)]:
        assert sweep(ddb_client,os.environ["TABLE_NAME"],ist(9,minute))["open"] == expected


def test_extract(monkeypatch):
    data = dict(text="24 cocoa cupcakes tomorrow at 6 pm")
    result = draft(data,ist(9,0))
    assert result["qty"]==24 and result["product"]=="Cocoa cupcakes"
    monkeypatch.setenv("INTAKE_MODEL","mock")
    runtime = Mock()
    for qty in (24, False, 120):
        runtime.converse.return_value = {"output":{"message":{"content":[{"text":json.dumps(
            {"product":"Cocoa cupcakes","qty":qty})}]}}}
        if qty is False or qty==120:
            with pytest.raises(ValueError):
                draft(dict(data,ai=True),ist(9,0),runtime)
        else:
            assert draft(dict(data,ai=True),ist(9,0),runtime)["engine"]=="Bedrock"


def test_staff_only(ddb_client,monkeypatch):
    monkeypatch.setenv("IDENTITY_POOL","enabled")
    event={"body":json.dumps({"action":"list","view":"baker"})}
    assert lambda_handler(event,client=ddb_client)["statusCode"]==401
    monkeypatch.setattr("bakeslot.identity.identity",lambda h:(request()["owner"],False))
    assert lambda_handler(event,client=ddb_client)["statusCode"]==403
    event["body"]=json.dumps({"action":"list","view":"customer"})
    assert lambda_handler(event,client=ddb_client)["statusCode"]==200



def test_verified_pool(monkeypatch):
    from bakeslot.identity import identity
    monkeypatch.setenv("IDENTITY_POOL","test")
    api = Mock()
    monkeypatch.setattr("bakeslot.identity.boto3.client",lambda _:api)
    sub = request()["owner"]
    attrs = [{"Name":"sub","Value":sub}]
    api.get_user.return_value = dict(Username="user",UserAttributes=attrs)
    api.admin_get_user.return_value = dict(Enabled=True,UserAttributes=attrs+[{"Name":"custom:staff","Value":"yes"}])
    headers = {"authorization":"Bearer "+request()["id"]}
    assert identity(headers) == (sub,True)
    api.admin_get_user.return_value = dict(Enabled=True,UserAttributes=[{"Name":"sub","Value":request()["owner"]}])
    assert identity(headers) is None


def test_customer_ack_and_retry(ddb_client,monkeypatch):
    c = ddb_client
    data = request()
    row, = invoke(c,"submit",**data)
    invoke(c,"approve",row)
    apply(c,outage(c))
    updated, = invoke(c,"list")
    original = c.batch_get_item
    attempts = []
    def flaky(**params):
        attempts.append(1)
        if len(attempts)==1:
            return {"Responses":{},"UnprocessedKeys":params["RequestItems"]}
        return original(**params)
    monkeypatch.setattr(c,"batch_get_item",flaky)
    response, = invoke(c,"ack",updated,view="customer",owner=data["owner"])
    assert len(attempts)==2 and response["followup"]=="ack"
    invoke(c,"ack",updated,view="customer",owner=data["owner"],code=409)
