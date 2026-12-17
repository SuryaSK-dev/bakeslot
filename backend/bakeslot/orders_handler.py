"""AWS Lambda handler for POST /orders."""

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
from bakeslot.models import IST
from bakeslot.reservations import (
    ReservationOutcome,
    is_transaction_conflict,
    reserve_order,
    serialize_plan,
)

MAX_IDEM_KEY_LEN = 128
MAX_CUSTOMISATION_LEN = 200
KNOWN_PRODUCTS = frozenset({"cake", "chocolate cake", "vanilla cake", "red velvet cake"})

_dynamodb_client: Any | None = None


def _get_dynamodb_client() -> Any:
    global _dynamodb_client
    if _dynamodb_client is None:
        _dynamodb_client = boto3.client("dynamodb")
    return _dynamodb_client


def lambda_handler(
    event: dict[str, Any],
    context: Any = None,
    *,
    client: Any | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Handle POST /orders from API Gateway HTTP API."""
    del context
    headers = lower_headers(event)
    auth_error = verify_passcode(headers)
    if auth_error is not None:
        return auth_error

    idempotency_key = headers.get("idempotency-key", "").strip()
    if not idempotency_key or len(idempotency_key) > MAX_IDEM_KEY_LEN:
        return json_response(
            400, {"error": "INVALID_IDEMPOTENCY_KEY", "message": "Valid Idempotency-Key header required"}
        )

    body, body_error = parse_json_body(event)
    if body_error is not None or body is None:
        return body_error or json_response(400, {"error": "INVALID_BODY", "message": "Invalid body"})

    product = str(body.get("product", "cake")).strip().lower()
    if product not in KNOWN_PRODUCTS:
        return json_response(400, {"error": "UNKNOWN_PRODUCT", "message": f"Unknown product: {product}"})

    customisation_raw = body.get("customisation")
    customisation: str | None = None
    if customisation_raw is not None:
        customisation = str(customisation_raw).strip()
        if len(customisation) > MAX_CUSTOMISATION_LEN:
            return json_response(400, {"error": "INVALID_CUSTOMISATION", "message": "Customisation text too long"})

    due_raw = body.get("due")
    if not due_raw:
        return json_response(400, {"error": "MISSING_DUE", "message": "Field 'due' is required"})
    try:
        due = datetime.fromisoformat(str(due_raw))
    except ValueError:
        return json_response(400, {"error": "INVALID_DUE", "message": "Field 'due' must be ISO-8601 datetime"})

    # Always use server time so clients cannot spoof "now" to bypass PAST_DUE.
    now = now_fn() if now_fn is not None else datetime.now(IST)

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
            return json_response(
                503,
                {
                    "error": "SERVICE_UNAVAILABLE",
                    "message": "Booking conflict while reserving slots; please try again.",
                },
            )
        raise

    if result.outcome == ReservationOutcome.IDEMPOTENCY_MISMATCH:
        return json_response(
            422,
            {
                "error": "IDEMPOTENCY_MISMATCH",
                "message": "Idempotency-Key already used with different due, product, or customisation",
            },
        )

    if result.outcome == ReservationOutcome.RESERVED and result.order is not None:
        payload = result.order.to_dict()
        payload["idempotent_replay"] = result.idempotent_replay
        return json_response(201, payload)

    if result.outcome == ReservationOutcome.REJECTED:
        return json_response(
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
    return json_response(
        409,
        {
            "error": "SLOT_CONFLICT",
            "reason": result.reason.value if result.reason else "SLOT_CONFLICT",
            "next_slot": alt,
        },
    )
