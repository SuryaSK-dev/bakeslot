"""AWS Lambda handler for POST /disruptions and POST /disruptions/{id}/approve."""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Callable

import boto3
from botocore.exceptions import ClientError

from bakeslot.http_utils import (
    json_response,
    lower_headers,
    parse_json_body,
    verify_passcode,
)
from bakeslot.models import IST, Resource
from bakeslot.recovery import ApproveOutcome, approve_disruption_plan, create_disruption_plan
from bakeslot.reservations import is_transaction_conflict

_dynamodb_client: Any | None = None


def _get_dynamodb_client() -> Any:
    global _dynamodb_client
    if _dynamodb_client is None:
        _dynamodb_client = boto3.client("dynamodb")
    return _dynamodb_client


def _extract_plan_id(event: dict[str, Any]) -> str:
    path_params = event.get("pathParameters") or {}
    if path_params.get("id"):
        return str(path_params["id"]).strip()
    raw_path = str(event.get("rawPath") or "")
    parts = [p for p in raw_path.split("/") if p]
    if len(parts) == 3 and parts[0] == "disruptions" and parts[2] == "approve":
        return parts[1].strip()
    return ""


def _handle_create_disruption(
    event: dict[str, Any],
    ddb: Any,
    table_name: str,
    now: datetime,
) -> dict[str, Any]:
    body, body_error = parse_json_body(event)
    if body_error is not None or body is None:
        return body_error or json_response(400, {"error": "INVALID_BODY", "message": "Invalid body"})

    resource_raw = str(body.get("resource", "")).strip().upper()
    try:
        resource = Resource(resource_raw)
    except ValueError:
        return json_response(
            400,
            {"error": "INVALID_RESOURCE", "message": "Field 'resource' must be BAKER, OVEN, or RIDER"},
        )

    start_raw = body.get("start")
    end_raw = body.get("end")
    if not start_raw or not end_raw:
        return json_response(400, {"error": "MISSING_WINDOW", "message": "Fields 'start' and 'end' are required"})
    try:
        start = datetime.fromisoformat(str(start_raw))
        end = datetime.fromisoformat(str(end_raw))
    except ValueError:
        return json_response(
            400, {"error": "INVALID_WINDOW", "message": "Fields 'start' and 'end' must be ISO-8601 datetimes"}
        )

    try:
        plan = create_disruption_plan(
            client=ddb,
            table_name=table_name,
            resource=resource,
            start=start,
            end=end,
            now=now,
        )
    except ValueError as exc:
        return json_response(400, {"error": "INVALID_WINDOW", "message": str(exc)})

    return json_response(201, plan.to_dict())


def _handle_approve_disruption(
    event: dict[str, Any],
    ddb: Any,
    table_name: str,
    now: datetime,
) -> dict[str, Any]:
    plan_id = _extract_plan_id(event)
    if not plan_id:
        return json_response(400, {"error": "MISSING_PLAN_ID", "message": "Disruption plan id is required"})

    try:
        result = approve_disruption_plan(
            client=ddb,
            table_name=table_name,
            plan_id=plan_id,
            now=now,
        )
    except ClientError as err:
        if is_transaction_conflict(err):
            return json_response(
                503,
                {"error": "SERVICE_UNAVAILABLE", "message": "Approval conflict; please try again."},
            )
        raise

    if result.outcome == ApproveOutcome.NOT_FOUND:
        return json_response(404, {"error": "NOT_FOUND", "message": result.message})
    if result.outcome == ApproveOutcome.STALE:
        return json_response(409, {"error": "STALE_PLAN", "message": result.message})
    if result.outcome == ApproveOutcome.TRANSACTION_TOO_LARGE:
        return json_response(400, {"error": "TRANSACTION_TOO_LARGE", "message": result.message})

    assert result.plan is not None
    payload = result.plan.to_dict()
    payload["applied_items"] = result.applied_items
    return json_response(200, payload)


def lambda_handler(
    event: dict[str, Any],
    context: Any = None,
    *,
    client: Any | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Handle POST /disruptions and POST /disruptions/{id}/approve."""
    del context
    headers = lower_headers(event)
    auth_error = verify_passcode(headers)
    if auth_error is not None:
        return auth_error

    table_name = os.environ["TABLE_NAME"]
    ddb = client or _get_dynamodb_client()
    now = now_fn() if now_fn is not None else datetime.now(IST)

    route_key = str(event.get("routeKey") or "")
    raw_path = str(event.get("rawPath") or "")
    if route_key == "POST /disruptions/{id}/approve" or raw_path.endswith("/approve"):
        return _handle_approve_disruption(event, ddb, table_name, now)
    return _handle_create_disruption(event, ddb, table_name, now)
