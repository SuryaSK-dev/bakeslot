"""Concurrent load test for the deployed BakeSlot POST /orders API."""

from __future__ import annotations

import argparse
import getpass
import json
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

import boto3

TARGET_DUE = "2026-12-19T18:00:00+05:30"
TARGET_DATE = "2026-12-19"
CONCURRENCY = 50
TRACKED_RESOURCES = ("BAKER", "OVEN", "RIDER")


def _orders_endpoint(api_url: str) -> str:
    base = api_url.rstrip("/")
    return base if base.endswith("/orders") else f"{base}/orders"


def _send_order(
    endpoint: str,
    passcode: str,
    due: str,
    run_id: str,
    index: int,
    barrier: threading.Barrier,
    timeout: float,
) -> tuple[int | None, str | None]:
    idem_key = f"loadtest-{run_id}-{index:02d}-{uuid.uuid4().hex[:8]}"
    payload = json.dumps({"product": "chocolate cake", "due": due}).encode("utf-8")
    req = urllib.request.Request(
        url=endpoint,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Idempotency-Key": idem_key,
            "X-Demo-Passcode": passcode,
        },
    )
    barrier.wait()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
            return resp.status, None
    except urllib.error.HTTPError as err:
        err.read()
        return err.code, None
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"


def _fetch_confirmed_orders_for_date(
    ddb_client: Any,
    table_name: str,
    target_date: str,
) -> list[dict[str, Any]]:
    orders: list[dict[str, Any]] = []
    kwargs: dict[str, Any] = {
        "TableName": table_name,
        "IndexName": "GSI1",
        "KeyConditionExpression": "GSI1PK = :pk",
        "ExpressionAttributeValues": {":pk": {"S": f"DAY#{target_date}"}},
    }
    while True:
        resp = ddb_client.query(**kwargs)
        for item in resp.get("Items", []):
            if item.get("status", {}).get("S") == "Confirmed":
                orders.append(item)
        last_key = resp.get("LastEvaluatedKey")
        if not last_key:
            break
        kwargs["ExclusiveStartKey"] = last_key
    return orders


def _find_resource_overlaps(orders: list[dict[str, Any]]) -> list[str]:
    intervals_by_resource: dict[str, list[tuple[datetime, datetime, str, str]]] = defaultdict(list)

    for item in orders:
        order_id = item["order_id"]["S"]
        schedule = json.loads(item["schedule"]["S"])
        for step_name, block in schedule.items():
            resource = block["resource"]
            if resource not in TRACKED_RESOURCES:
                continue
            start = datetime.fromisoformat(block["start"])
            end = datetime.fromisoformat(block["end"])
            intervals_by_resource[resource].append((start, end, order_id, step_name))

    overlaps: list[str] = []
    for resource in TRACKED_RESOURCES:
        intervals = sorted(intervals_by_resource[resource], key=lambda entry: (entry[0], entry[1]))
        active_end: datetime | None = None
        active_order = ""
        active_step = ""
        for start, end, order_id, step_name in intervals:
            if active_end is not None and start < active_end:
                overlaps.append(
                    f"{resource} overlap: {active_order}.{active_step} (ends {active_end.isoformat()}) "
                    f"vs {order_id}.{step_name} (starts {start.isoformat()})"
                )
            if active_end is None or end > active_end:
                active_end = end
                active_order = order_id
                active_step = step_name
    return overlaps


def main() -> int:
    parser = argparse.ArgumentParser(description="Concurrent load test for BakeSlot POST /orders.")
    parser.add_argument("api_url", help="Deployed HTTP API base URL or /orders endpoint")
    parser.add_argument("table_name", help="Deployed DynamoDB table name")
    parser.add_argument("--region", default="ap-south-1", help="AWS region for DynamoDB (default: ap-south-1)")
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP request timeout in seconds")
    args = parser.parse_args()

    passcode = getpass.getpass("Demo passcode: ")
    if not passcode:
        print("FAIL: empty passcode")
        return 1

    endpoint = _orders_endpoint(args.api_url)
    run_id = uuid.uuid4().hex[:8]
    barrier = threading.Barrier(CONCURRENCY)
    results: list[tuple[int | None, str | None]] = [(None, None)] * CONCURRENCY

    def worker(idx: int) -> None:
        results[idx] = _send_order(
            endpoint=endpoint,
            passcode=passcode,
            due=TARGET_DUE,
            run_id=run_id,
            index=idx,
            barrier=barrier,
            timeout=args.timeout,
        )

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(CONCURRENCY)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # Clear sensitive variable reference once requests complete.
    passcode = ""

    counts: Counter[str] = Counter()
    other_details: Counter[str] = Counter()
    for status, err_msg in results:
        if status in (201, 409, 429, 503):
            counts[str(status)] += 1
        else:
            counts["other"] += 1
            detail = f"HTTP {status}" if status is not None else (err_msg or "unknown error")
            other_details[detail] += 1

    print(f"Endpoint: {endpoint}")
    print(f"Due time: {TARGET_DUE} ({CONCURRENCY} concurrent requests)")
    print(
        "Responses: "
        f"201={counts['201']}, "
        f"409={counts['409']}, "
        f"429={counts['429']}, "
        f"503={counts['503']}, "
        f"other={counts['other']}"
    )
    if other_details:
        for detail, count in other_details.items():
            print(f"  other detail ({count}x): {detail}")

    # Wait for GSI eventual consistency before reading confirmed orders.
    time.sleep(3)
    ddb = boto3.client("dynamodb", region_name=args.region)
    confirmed_orders = _fetch_confirmed_orders_for_date(ddb, args.table_name, TARGET_DATE)
    overlaps = _find_resource_overlaps(confirmed_orders)

    print(f"Confirmed orders in DynamoDB for {TARGET_DATE}: {len(confirmed_orders)}")
    print(f"Resource overlaps (BAKER/OVEN/RIDER): {len(overlaps)}")
    for msg in overlaps:
        print(f"  {msg}")

    passed = counts["201"] == 1 and len(confirmed_orders) == 1 and len(overlaps) == 0
    if passed:
        print("PASS")
        return 0

    reasons: list[str] = []
    if counts["201"] != 1:
        reasons.append(f"expected exactly 1 HTTP 201, got {counts['201']}")
    if len(confirmed_orders) != 1:
        reasons.append(
            f"expected exactly 1 confirmed order in DynamoDB for {TARGET_DATE}, got {len(confirmed_orders)}"
        )
    if overlaps:
        reasons.append(f"found {len(overlaps)} resource overlap(s)")
    print(f"FAIL: {'; '.join(reasons)}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
