"""Delivery exceptions derived from the authoritative booking, never from sensor guesses."""
import json
import os
from datetime import datetime, timedelta

import boto3
from botocore.exceptions import ClientError

from .models import IST
from .batches import STAGES


def notice(row, now):
    status = row["status"]
    if status in ("Delivered", "Declined"):
        return None
    if status == "Unfulfillable":
        return "Call customer", "No replacement slot. Arrange a new delivery directly."
    if status in ("Review", "Time offered"):
        if now - datetime.fromisoformat(row["created"]) < timedelta(minutes=15):
            return None
        return ("Review overdue", "Check capacity and respond to this request.") if status == "Review" else (
            "Offer pending", "The customer has not accepted. Capacity is not held.")
    if row.get("followup") == "call":
        return "Call requested", "The customer needs help with the revised time."
    if row.get("followup") == "pending":
        return "Time changed", "Waiting for the customer to acknowledge the new delivery."
    steps = row["plan"]["steps"]
    target = {"Confirmed": steps[0]["start"], "In production": steps[-1]["start"],
              "Packed": steps[-1]["start"], "Out for delivery": steps[-1]["end"]}[status]
    if now >= datetime.fromisoformat(target):
        return "Check progress", f"Last update was {status}. Check the kitchen before changing any promise."
    return None


def inspect(client, table, now):
    from .workflow_handler import hydrate, order_key
    query = dict(TableName=table, ConsistentRead=True, KeyConditionExpression="PK = :p",
                 ExpressionAttributeValues={":p": {"S": "DESK"}})
    while True:
        page = client.query(**query)
        for item in page["Items"]:
            row = json.loads(item["body"]["S"])
            if row["status"] in STAGES[:-1]:
                order = client.get_item(TableName=table, Key=order_key(row["id"]),
                                        ConsistentRead=True).get("Item")
                if not order or order["status"]["S"] == "Delivered":
                    continue
                hydrate(row, order)
            problem = notice(row, now)
            if problem:
                yield row, problem[0]
        if not page.get("LastEvaluatedKey"):
            return
        query["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def sweep(client, table, now, publish=None):
    count = sent = 0
    for row, reason in inspect(client, table, now):
        count += 1
        if not publish:
            continue
        key = {"PK": {"S": "ALERT#" + row["id"]},
               "SK": {"S": f'{reason}#{row["rev"]}#{row.get("version",0)}'}}
        # Claim an expiring lease. Retry a failed publish on a later sweep.
        stamp = int(now.timestamp())
        try:
            client.put_item(TableName=table, Item={**key,"lease":{"N":str(stamp+120)}},
                            ConditionExpression="attribute_not_exists(PK) OR lease < :now",
                            ExpressionAttributeValues={":now":{"N":str(stamp)}})
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                continue
            raise
        publish(reason)
        client.update_item(TableName=table, Key=key, UpdateExpression="SET sentAt = :now REMOVE lease",
                           ExpressionAttributeValues={":now":{"N":str(stamp)},":lease":{"N":str(stamp+120)}},
                           ConditionExpression="lease = :lease")
        sent += 1
    return {"open":count,"sent":sent}


def handler(event, context):
    def publish(reason):
        boto3.client("sns").publish(TopicArn=os.environ["TOPIC"], Subject="BakeSlot kitchen review",
            Message=f"{reason}. Open the bakery inbox and review outstanding requests.")
    return sweep(boto3.client("dynamodb"),os.environ["TABLE_NAME"],datetime.now(IST),
                 publish if event.get("dispatch") is True else None)

