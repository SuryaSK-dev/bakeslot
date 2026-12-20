"""Optional local review fixtures. Export only anonymized schedule fields."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import boto3

SNAPSHOT = Path(__file__).resolve().parents[1] / ".aws-sam" / "review-days.json"


def export_days(days):
    session = boto3.Session(region_name="ap-south-1")
    stack = session.client("cloudformation").describe_stacks(StackName="bakeslot")["Stacks"][0]
    table = next(o["OutputValue"] for o in stack["Outputs"] if o["OutputKey"] == "TableName")
    db = session.client("dynamodb")
    ids = {}
    rows = []
    for day in days:
        datetime.strptime(day, "%Y-%m-%d")
        for index in (True, False):
            key = "GSI1PK" if index else "PK"
            attrs = ("order_id product status due schedule version durations" if index
                     else "SK order_id outage_id step").split()
            names = {f"#a{i}": k for i,k in enumerate(attrs)}
            options = dict(TableName=table, KeyConditionExpression=key + " = :day",
                           ExpressionAttributeValues={":day":{"S":"DAY#"+day}},
                           ProjectionExpression=",".join(names), ExpressionAttributeNames=names)
            if index:
                options["IndexName"] = "GSI1"
            else:
                options["ConsistentRead"] = True
            for page in db.get_paginator("query").paginate(**options):
                for item in page["Items"]:
                    for attr in ("order_id","outage_id"):
                        if attr in item:
                            item[attr]["S"] = ids.setdefault(item[attr]["S"], str(uuid4()))
                    if index:
                        uid = "ORDER#" + item["order_id"]["S"]
                        item.update(PK={"S":uid}, SK={"S":"META"}, GSI1PK={"S":"DAY#"+day}, GSI1SK={"S":uid})
                    else:
                        item["PK"] = {"S":"DAY#"+day}
                    rows.append(item)
    SNAPSHOT.parent.mkdir(exist_ok=True)
    SNAPSHOT.write_text(json.dumps(dict(days=days, rows=rows)), encoding="utf8")
    print("Anonymized order and slot records:", len(rows))


def populate(client, *, history=True):
    from bakeslot.workflow_handler import run
    table = "local-bakeslot"
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf8")) if history and SNAPSHOT.exists() else {"days":[], "rows":[]}
    for item in snapshot["rows"]:
        client.put_item(TableName=table, Item=item)
    now = datetime.now(timezone(timedelta(hours=5,minutes=30)))
    day = (now + timedelta(days=4)).date().isoformat()
    assert day not in snapshot["days"]
    for name, qty, due, product in [
        ("Juniper Studio",24,"18:00","Cocoa cupcakes"), ("Amal",1,"12:30","Chocolate cake"),
        ("Nila",12,"16:30","Berry cupcakes"), ("North Hall",12,"18:00","Berry cupcakes")]:
        uid = str(uuid4())
        data = dict(action="submit", owner=str(uuid4()), view="baker", id=uid, name=name,
                    qty=qty, due=day+"T"+due, product=product, address="Practice order", note="")
        order = next(o for o in run(client,table,data,now) if o["id"] == uid)
        if name != "North Hall":
            assert order["plan"]["due"] == order["requested"]
            run(client,table,dict(data,action="approve",status="Review",rev=1,plan=order["plan"]),now)
    return {"practice":day,"archive":snapshot["days"]}


if __name__ == "__main__":
    import sys
    export_days(sys.argv[1:])
