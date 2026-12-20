"""Seed 7 realistic festive demo orders on 2026-12-22 via the live BakeSlot API."""

from __future__ import annotations

import argparse
import getpass
import json
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any

TARGET_DATE = "2026-12-22"


@dataclass(frozen=True)
class SeedOrderSpec:
    """Specification for one demo order to seed."""

    label: str
    hinglish_text: str | None = None
    product: str | None = None
    due: str | None = None
    customisation: str | None = None


DEMO_ORDERS: tuple[SeedOrderSpec, ...] = (
    SeedOrderSpec(
        label="Festive Birthday (Hinglish via /parse-order)",
        hinglish_text="22 dec dopahar 12 baje red velvet cake, Happy Birthday Ananya",
    ),
    SeedOrderSpec(
        label="Afternoon Truffle",
        product="chocolate cake",
        due=f"{TARGET_DATE}T13:15:00+05:30",
        customisation="eggless, dark chocolate truffle",
    ),
    SeedOrderSpec(
        label="Christmas Vanilla (Hinglish via /parse-order)",
        hinglish_text="22 dec dopahar dhai baje vanilla cake, eggless, Merry Christmas",
    ),
    SeedOrderSpec(
        label="Christmas Gift Box",
        product="cake",
        due=f"{TARGET_DATE}T15:45:00+05:30",
        customisation="Merry Christmas, plum festive gift box",
    ),
    SeedOrderSpec(
        label="Evening Chocolate (Hinglish via /parse-order)",
        hinglish_text="22 dec shaam 5 baje chocolate cake, less sugar, gold sprinkles",
    ),
    SeedOrderSpec(
        label="Evening Anniversary (Hinglish via /parse-order)",
        hinglish_text="22 dec shaam saade 6 baje red velvet cake, Happy Anniversary",
    ),
    SeedOrderSpec(
        label="Night Festive Dessert",
        product="vanilla cake",
        due=f"{TARGET_DATE}T20:00:00+05:30",
        customisation="eggless, Merry Christmas berry glaze",
    ),
)


def _normalize_base_url(api_url: str) -> str:
    base = api_url.strip().rstrip("/")
    for suffix in ("/orders", "/parse-order", "/schedule", "/disruptions"):
        if base.endswith(suffix):
            return base[: -len(suffix)]
    return base


def _post_json(
    url: str,
    payload: dict[str, Any],
    passcode: str,
    timeout: float,
    extra_headers: dict[str, str] | None = None,
) -> tuple[int | None, dict[str, Any], str | None]:
    headers = {
        "Content-Type": "application/json",
        "X-Demo-Passcode": passcode,
    }
    if extra_headers:
        headers.update(extra_headers)

    req = urllib.request.Request(
        url=url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw) if raw else {}
            return resp.status, data if isinstance(data, dict) else {"raw": data}, None
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            data = {"raw": raw}
        return err.code, data if isinstance(data, dict) else {"raw": data}, None
    except Exception as exc:  # noqa: BLE001
        return None, {}, f"{type(exc).__name__}: {exc}"


def _format_order_result(status: int | None, body: dict[str, Any], err: str | None) -> str:
    if err is not None:
        return f"ERROR ({err})"
    if status == 201:
        order_id = body.get("order_id", "unknown")
        due = body.get("due", "")
        product = body.get("product", "")
        return f"201 Created | order_id={order_id} | {product} | due={due}"
    if status == 409:
        reason = body.get("reason", body.get("error", "SLOT_CONFLICT"))
        next_slot = body.get("next_slot")
        next_due = next_slot.get("due") if isinstance(next_slot, dict) else None
        extra = f" | next_slot={next_due}" if next_due else ""
        return f"409 Conflict | reason={reason}{extra}"
    msg = body.get("message") or body.get("error") or str(body)
    return f"HTTP {status} | {msg}"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Seed 7 realistic festive BakeSlot orders for 2026-12-22 via the live API."
    )
    parser.add_argument("api_url", help="Deployed BakeSlot HTTP API base URL")
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP request timeout in seconds (default: 15)")
    args = parser.parse_args()

    passcode = getpass.getpass("Demo passcode: ")
    if not passcode:
        print("FAIL: empty passcode")
        return 1

    base_url = _normalize_base_url(args.api_url)
    parse_url = f"{base_url}/parse-order"
    orders_url = f"{base_url}/orders"
    run_id = uuid.uuid4().hex[:8]

    counts = {"201": 0, "409": 0, "other": 0}

    try:
        print(f"Seeding {len(DEMO_ORDERS)} festive orders for {TARGET_DATE} via {base_url}")
        for idx, spec in enumerate(DEMO_ORDERS, start=1):
            print(f"\n[{idx}/{len(DEMO_ORDERS)}] {spec.label}")

            if spec.hinglish_text is not None:
                p_status, p_body, p_err = _post_json(
                    url=parse_url,
                    payload={"text": spec.hinglish_text},
                    passcode=passcode,
                    timeout=args.timeout,
                )
                if p_err is not None or p_status != 200:
                    detail = p_err or f"HTTP {p_status}: {p_body.get('message') or p_body}"
                    print(f"  POST /parse-order -> FAILED ({detail})")
                    counts["other"] += 1
                    continue

                product = p_body.get("product")
                due = p_body.get("due")
                customisation = p_body.get("customisation")
                confidence = p_body.get("confidence")
                missing = p_body.get("missing") or []
                print(
                    f"  POST /parse-order -> 200 | text={spec.hinglish_text!r}\n"
                    f"    parsed: product={product!r}, due={due!r}, "
                    f"customisation={customisation!r}, confidence={confidence}, missing={missing}"
                )
                if missing or not product or not due:
                    print("  Skipping POST /orders because parsed output has missing fields.")
                    counts["other"] += 1
                    continue
            else:
                product = spec.product
                due = spec.due
                customisation = spec.customisation

            order_payload: dict[str, Any] = {
                "product": product,
                "due": due,
            }
            if customisation:
                order_payload["customisation"] = customisation

            idem_key = f"seed-20261222-{idx:02d}-{run_id}"
            o_status, o_body, o_err = _post_json(
                url=orders_url,
                payload=order_payload,
                passcode=passcode,
                timeout=args.timeout,
                extra_headers={"Idempotency-Key": idem_key},
            )
            print(f"  POST /orders -> {_format_order_result(o_status, o_body, o_err)}")

            if o_status == 201:
                counts["201"] += 1
            elif o_status == 409:
                counts["409"] += 1
            else:
                counts["other"] += 1
    finally:
        # Clear sensitive variable reference once requests complete.
        passcode = ""

    print(
        f"\nSummary for {TARGET_DATE}: "
        f"201={counts['201']}, 409={counts['409']}, other={counts['other']}"
    )
    return 0 if counts["other"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
