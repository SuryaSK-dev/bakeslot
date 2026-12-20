import pytest
from winter import WinterService, POLICIES, WEATHER

def test_winter():
    service=WinterService()
    r=service.execute(dict(action="create",config=dict(Baker=3,Oven=2,Rider=3,seed=24,count=50,day="2026-12-24",source="Generated")))
    assert len(r["orders"])==50 and r["merged"]["shared"]>0
    old=r["active"]
    for weather,buffer in WEATHER.items():
        service.execute(dict(action="preview",id=r["id"],rev=r["rev"],incident=dict(start=56,end=68,unit="Oven 1",weather=weather,priority=POLICIES[0])))
        assert r["active"] is old
        for plan in r["options"]:
            claims=set()
            for task in plan["tasks"]:
                if task["label"]=="Ride":
                    assert task["end"]-task["start"]==2+buffer
                if task["unit"]:
                    for t in range(task["start"],task["end"]):
                        k=(task["unit"],t)
                        assert k not in claims
                        claims.add(k)
            for uid in plan["arrivals"]:
                chain=[t for t in plan["tasks"] if uid in t["ids"]]
                assert [t["label"] for t in chain]==["Prep","Bake","Cool","Decorate","Ride"]
                assert all(a["end"]<=b["start"] for a,b in zip(chain,chain[1:]))
    with pytest.raises(ValueError):
        service.execute(dict(action="approve",id=r["id"],rev=1,choice=0))
    service.execute(dict(action="approve",id=r["id"],rev=r["rev"],choice=r["choice"]))
    assert r["approved"] and r["active"] is r["options"][r["choice"]]
