"""AWS Lambda handler for POST /orders."""

from __future__ import annotations

import hmac
import json
import os
from datetime import datetime
from typing import Any, Callable

import boto3
from botocore.exceptions import ClientError

from bakeslot.models import IST
from bakeslot.reservations import (
    ReservationOutcome,
    is_transaction_conflict,
    reserve_order,
    serialize_plan,
)

MAX_BODY_BYTES = 4096
MAX_IDEM_KEY_LEN = 128
MAX_CUSTOMISATION_LEN = 200
KNOWN_PRODUCTS = frozenset({"cake", "chocolate cake", "vanilla cake", "red velvet cake"})

_dynamodb_client: Any | None = None


def _get_dynamodb_client() -> Any:
    global _dynamodb_client
    if _dynamodb_client is None:
        _dynamodb_client = boto3.client("dynamodb")
    return _dynamodb_client


def _default_now() -> datetime:
    return datetime.now(IST)


def _json_response(status_code: int, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload),
    }


def _lower_headers(event: dict[str, Any]) -> dict[str, str]:
    raw = event.get("headers") or {}
    return {str(k).lower(): str(v) for k, v in raw.items() if v is not None}


def lambda_handler(
    event: dict[str, Any],
    context: Any = None,
    *,
    client: Any | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Handle POST /orders from API Gateway HTTP API."""
    del context
    expected_passcode = os.environ.get("DEMO_PASSCODE", "")
    headers = _lower_headers(event)
    provided_passcode = headers.get("x-demo-passcode", "")

    if not expected_passcode or not hmac.compare_digest(provided_passcode, expected_passcode):
        return _json_response(401, {"error": "UNAUTHORIZED", "message": "Invalid or missing passcode"})

    idempotency_key = headers.get("idempotency-key", "").strip()
    if not idempotency_key or len(idempotency_key) > MAX_IDEM_KEY_LEN:
        return _json_response(
            400, {"error": "INVALID_IDEMPOTENCY_KEY", "message": "Valid Idempotency-Key header required"}
        )

    raw_body = event.get("body") or ""
    if len(raw_body.encode("utf-8")) > MAX_BODY_BYTES:
        return _json_response(400, {"error": "PAYLOAD_TOO_LARGE", "message": "Request body exceeds limit"})

    try:
        body = json.loads(raw_body) if raw_body else {}
    except json.JSONDecodeError:
        return _json_response(400, {"error": "INVALID_JSON", "message": "Body must be valid JSON"})

    if not isinstance(body, dict):
        return _json_response(400, {"error": "INVALID_BODY", "message": "JSON object required"})

    product = str(body.get("product", "cake")).strip().lower()
    if product not in KNOWN_PRODUCTS:
        return _json_response(400, {"error": "UNKNOWN_PRODUCT", "message": f"Unknown product: {product}"})

    customisation_raw = body.get("customisation")
    customisation: str | None = None
    if customisation_raw is not None:
        customisation = str(customisation_raw).strip()
        if len(customisation) > MAX_CUSTOMISATION_LEN:
            return _json_response(400, {"error": "INVALID_CUSTOMISATION", "message": "Customisation text too long"})

    due_raw = body.get("due")
    if not due_raw:
        return _json_response(400, {"error": "MISSING_DUE", "message": "Field 'due' is required"})
    try:
        due = datetime.fromisoformat(str(due_raw))
    except ValueError:
        return _json_response(400, {"error": "INVALID_DUE", "message": "Field 'due' must be ISO-8601 datetime"})

    # Always use server time so clients cannot spoof "now" to bypass PAST_DUE.
    now = (now_fn or _default_now)()

    table_name = os.environ["TABLE_NAME"]
    ddb = client or _get_dynamodb_client()
    try:
        result = reserve_order(
            client=ddb,
            table_name=table_name,
            idempotency_key=idempotency_key,
            due=due,
            now=now,
            product=product,
            customisation=customisation,
        )
    except ClientError as err:
        if is_transaction_conflict(err):
            return _json_response(
                503,
                {
                    "error": "SERVICE_UNAVAILABLE",
                    "message": "Booking conflict while reserving slots; please try again.",
                },
            )
        raise

    if result.outcome == ReservationOutcome.IDEMPOTENCY_MISMATCH:
        return _json_response(
            422,
            {
                "error": "IDEMPOTENCY_MISMATCH",
                "message": "Idempotency-Key already used with different due, product, or customisation",
            },
        )

    if result.outcome == ReservationOutcome.RESERVED and result.order is not None:
        payload = result.order.to_dict()
        payload["idempotent_replay"] = result.idempotent_replay
        return _json_response(201, payload)

    if result.outcome == ReservationOutcome.REJECTED:
        return _json_response(
            400,
            {
                "error": result.reason.value if result.reason else "REJECTED",
                "message": "Requested delivery time is invalid or in the past",
            },
        )

    alt = (
        {
            "due": result.alternative_plan.due.isoformat(),
            "schedule": serialize_plan(result.alternative_plan),
        }
        if result.alternative_plan is not None
        else None
    )
    return _json_response(
        409,
        {
            "error": "SLOT_CONFLICT",
            "reason": result.reason.value if result.reason else "SLOT_CONFLICT",
            "next_slot": alt,
        },
    )
