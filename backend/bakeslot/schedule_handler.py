"""AWS Lambda handler and DynamoDB queries for GET /schedule?date=YYYY-MM-DD."""

from __future__ import annotations

import json
import os
from datetime import date, datetime
from typing import Any

import boto3

from bakeslot.http_utils import json_response, lower_headers, verify_passcode
from bakeslot.models import IST, SLOT_DELTA, Resource, to_ist

_dynamodb_client: Any | None = None
STEP_ORDER = ("prep", "bake", "decorate", "ride")


def _get_dynamodb_client() -> Any:
    global _dynamodb_client
    if _dynamodb_client is None:
        _dynamodb_client = boto3.client("dynamodb")
    return _dynamodb_client


def _query_all(client: Any, **kwargs: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    while True:
        resp = client.query(**kwargs)
        items.extend(resp.get("Items", []))
        last_key = resp.get("LastEvaluatedKey")
        if not last_key:
            break
        kwargs["ExclusiveStartKey"] = last_key
    return items


def _serialize_steps(schedule_map: dict[str, dict[str, str]]) -> list[dict[str, str]]:
    steps: list[dict[str, str]] = []
    for step_name in STEP_ORDER:
        if step_name not in schedule_map:
            continue
        block = schedule_map[step_name]
        steps.append(
            {
                "step": step_name,
                "resource": block["resource"],
                "start": block["start"],
                "end": block["end"],
            }
        )
    return steps


def _parse_slot_item(target_date: date, item: dict[str, Any]) -> dict[str, Any] | None:
    sk = item["SK"]["S"]
    if "#" not in sk:
        return None
    res_str, hhmm = sk.split("#", 1)
    try:
        resource = Resource(res_str)
        start = datetime(target_date.year, target_date.month, target_date.day, int(hhmm[:2]), int(hhmm[2:4]), tzinfo=IST)
    except (ValueError, IndexError):
        return None

    outage_id = item.get("outage_id", {}).get("S")
    order_id = item.get("order_id", {}).get("S")
    return {
        "resource": resource.value,
        "time": hhmm,
        "start": start.isoformat(),
        "end": (start + SLOT_DELTA).isoformat(),
        "kind": "outage" if outage_id else "order",
        "owner": outage_id or order_id or "",
        "step": item.get("step", {}).get("S", "outage" if outage_id else ""),
    }


def get_schedule_for_date(client: Any, table_name: str, target_date: date) -> dict[str, Any]:
    """Return orders (with their steps) and occupied slots for `target_date`."""
    day_pk = f"DAY#{target_date.isoformat()}"
    order_items = _query_all(
        client,
        TableName=table_name,
        IndexName="GSI1",
        KeyConditionExpression="GSI1PK = :pk",
        ExpressionAttributeValues={":pk": {"S": day_pk}},
    )
    slot_items = _query_all(
        client,
        TableName=table_name,
        KeyConditionExpression="PK = :pk",
        ExpressionAttributeValues={":pk": {"S": day_pk}},
        ConsistentRead=True,
    )

    orders: list[dict[str, Any]] = []
    for item in order_items:
        schedule_map = json.loads(item["schedule"]["S"])
        entry: dict[str, Any] = {
            "order_id": item["order_id"]["S"],
            "product": item["product"]["S"],
            "status": item["status"]["S"],
            "due": to_ist(datetime.fromisoformat(item["due"]["S"])).isoformat(),
            "version": int(item["version"]["N"]),
            "schedule": schedule_map,
            "steps": _serialize_steps(schedule_map),
        }
        if "customisation" in item:
            entry["customisation"] = item["customisation"]["S"]
        orders.append(entry)

    orders.sort(key=lambda o: (o["due"], o["order_id"]))

    slots = [parsed for item in slot_items if (parsed := _parse_slot_item(target_date, item)) is not None]
    slots.sort(key=lambda s: (s["start"], s["resource"]))

    return {
        "date": target_date.isoformat(),
        "orders": orders,
        "slots": slots,
    }


def lambda_handler(
    event: dict[str, Any],
    context: Any = None,
    *,
    client: Any | None = None,
) -> dict[str, Any]:
    """Handle GET /schedule?date=YYYY-MM-DD from API Gateway HTTP API."""
    del context
    headers = lower_headers(event)
    auth_error = verify_passcode(headers)
    if auth_error is not None:
        return auth_error

    query_params = event.get("queryStringParameters") or {}
    date_raw = (query_params.get("date") or "").strip()
    if not date_raw:
        return json_response(400, {"error": "MISSING_DATE", "message": "Query parameter 'date' (YYYY-MM-DD) is required"})
    try:
        target_date = date.fromisoformat(date_raw)
    except ValueError:
        return json_response(400, {"error": "INVALID_DATE", "message": "Query parameter 'date' must be YYYY-MM-DD"})

    table_name = os.environ["TABLE_NAME"]
    ddb = client or _get_dynamodb_client()
    payload = get_schedule_for_date(ddb, table_name, target_date)
    return json_response(200, payload)
