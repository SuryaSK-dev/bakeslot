"""Shared HTTP helpers for BakeSlot API Gateway Lambda handlers."""

from __future__ import annotations

import hmac
import json
import os
from typing import Any

MAX_BODY_BYTES = 4096


def lower_headers(event: dict[str, Any]) -> dict[str, str]:
    """Return lower-cased HTTP headers from an API Gateway event."""
    raw = event.get("headers") or {}
    return {str(k).lower(): str(v) for k, v in raw.items() if v is not None}


def json_response(status_code: int, payload: dict[str, Any]) -> dict[str, Any]:
    """Format an API Gateway HTTP API JSON response."""
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload),
    }


def verify_passcode(headers: dict[str, str], *, customer=False) -> dict[str, Any] | None:
    """Return a 401 response if X-Demo-Passcode is missing or invalid, else None."""
    if os.getenv("IDENTITY_POOL"):
        from .identity import identity
        user = identity(headers)
        if not user:
            return json_response(401, {"message":"Sign in again."})
        headers["verified-sub"] = user[0]
        headers["verified-staff"] = "yes" if user[1] else "no"
        if not customer and not user[1]:
            return json_response(403, {"message":"Staff access required."})
        return None
    expected_passcode = os.environ.get("DEMO_PASSCODE", "")
    provided_passcode = headers.get("x-demo-passcode", "")
    if not expected_passcode or not hmac.compare_digest(provided_passcode, expected_passcode):
        return json_response(401, {"error": "UNAUTHORIZED", "message": "Invalid or missing passcode"})
    return None


def parse_json_body(event: dict[str, Any], limit: int = MAX_BODY_BYTES) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Parse and validate a JSON object body within MAX_BODY_BYTES."""
    raw_body = event.get("body") or ""
    if len(raw_body.encode("utf-8")) > limit:
        return None, json_response(400, {"error": "PAYLOAD_TOO_LARGE", "message": "Request body exceeds limit"})

    try:
        body = json.loads(raw_body) if raw_body else {}
    except json.JSONDecodeError:
        return None, json_response(400, {"error": "INVALID_JSON", "message": "Body must be valid JSON"})

    if not isinstance(body, dict):
        return None, json_response(400, {"error": "INVALID_BODY", "message": "JSON object required"})

    return body, None
