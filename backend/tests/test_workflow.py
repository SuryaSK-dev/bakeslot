from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from uuid import uuid4

import pytest

from bakeslot.models import IST
from workflow import handle


@pytest.fixture
def desk(tmp_path):
    def send(action, row=None, **kwargs):
        data = dict(action=action, view="baker", **kwargs)
        if row:
            data.update(id=row["id"], status=row["status"], plan=row["plan"])
        return handle(data, tmp_path/"orders.db", datetime(2026, 12, 20, 10, tzinfo=IST))
    return send


def order(qty=24):
    return dict(id=str(uuid4()), owner=str(uuid4()), name="Party", product="Cocoa cupcakes",
                address="Hall", note="", qty=qty, due="2026-12-24T18:00")


def test_trays_and_replay(desk):
    data = order(25)
    desk("submit", **data)
    row, = desk("submit", **data)
    assert row["total"] == 2375 and row["trays"] == 3
    assert sum(s["resource"] == "OVEN" for s in row["plan"]["steps"]) == 3
    with pytest.raises(ValueError):
        desk("submit", **{**data, "qty": 12})


def test_competing_approvals(desk):
    desk("submit", **order())
    rows = desk("submit", **order())
    def attempt(row):
        try:
            desk("approve", row)
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(attempt, rows)) == 1
    pending = next(r for r in desk("list") if r["status"]=="Review")
    assert pending["plan"]["due"] > pending["requested"]


def test_lost_offer_requires_another_review(desk):
    first, = desk("submit", **order())
    desk("approve", first)
    data = order(12)
    second = desk("submit", **data)[0]
    offer = desk("approve", second)[0]
    assert offer["status"] == "Time offered"
    other = order(12)
    other["due"] = offer["plan"]["due"][:16]
    third = desk("submit", **other)[0]
    with pytest.raises(ValueError):
        desk("accept", offer, owner=other["owner"])
    rows = desk("approve", third)
    assert "Capacity changed" in rows[1]["history"][-1]
    with pytest.raises(ValueError):
        desk("accept", offer, owner=data["owner"])
    assert rows[1]["status"] == "Review"


def test_limits(desk):
    for qty in (0, -1, 73, 1.5, True):
        with pytest.raises(ValueError):
            desk("submit", **order(qty))
