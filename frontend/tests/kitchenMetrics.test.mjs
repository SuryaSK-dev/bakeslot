import { test } from "node:test";
import assert from "node:assert/strict";
import { workload, impact } from "../src/kitchenMetrics.ts";

test("Rider hours exclude off-duty time and outages, with no double counting",()=>{
  const slots=["0830","0900","0915","0930","0930"].map((time,i)=>({resource:"RIDER",time,kind:i<3?"outage":"order"}));
  const day=workload({slots},"RIDER");
  assert.equal(day.available,690);
  assert.equal(day.booked,15);
  assert.equal(day.blocked,30);
  assert.equal(day.percent,2);
  assert.equal(day.cells.filter(c=>c.kind==="off").length,12);
});

test("A closed shift has no utilization percentage",()=>{
  const slots=workload({slots:[]},"OVEN").cells.map(c=>({resource:"OVEN",time:c.time,kind:"outage"}));
  assert.equal(workload({slots},"OVEN").percent,null);
});

test("Delay crosses midnight, excludes missing alternatives and counts follow-ups",()=>{
  const plan={changes:[
    {outcome:"KEPT_PROMISE"},
    {outcome:"RESCHEDULED",promised_due:"2026-12-24T21:00+05:30",new_due:"2026-12-25T09:30+05:30"},
    {outcome:"UNFULFILLABLE",new_due:null}
  ]};
  assert.deepEqual(impact(plan),{kept:1,moved:1,lost:1,delay:750,contact:2});
});
