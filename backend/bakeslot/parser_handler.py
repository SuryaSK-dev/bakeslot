"""AWS Lambda handler for POST /parse-order."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

from bakeslot.http_utils import (
    json_response,
    lower_headers,
    parse_json_body,
    verify_passcode,
)
from bakeslot.models import IST
from bakeslot.parser import parse_order_text

MAX_TEXT_LEN = 500


def lambda_handler(
    event: dict[str, Any],
    context: Any = None,
    *,
    now_fn: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Handle POST /parse-order from API Gateway HTTP API."""
    del context
    headers = lower_headers(event)
    auth_error = verify_passcode(headers)
    if auth_error is not None:
        return auth_error

    body, body_error = parse_json_body(event)
    if body_error is not None or body is None:
        return body_error or json_response(400, {"error": "INVALID_BODY", "message": "Invalid body"})

    raw_text = body.get("text")
    if not isinstance(raw_text, str) or not raw_text.strip():
        return json_response(400, {"error": "MISSING_TEXT", "message": "Field 'text' is required"})

    text = raw_text.strip()
    if len(text) > MAX_TEXT_LEN:
        return json_response(
            400, {"error": "TEXT_TOO_LONG", "message": f"Field 'text' must be <= {MAX_TEXT_LEN} characters"}
        )

    now = now_fn() if now_fn is not None else datetime.now(IST)
    parsed = parse_order_text(text=text, now=now)
    return json_response(200, parsed.to_dict())
