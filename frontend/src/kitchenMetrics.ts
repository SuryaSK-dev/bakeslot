import type { DisruptionPlan, Resource, ScheduleResponse } from "./types";

export function duration(minutes:number) {
  const hours = Math.floor(minutes/60);
  return [hours && hours+"h", minutes%60 && minutes%60+"m"].filter(Boolean).join(" ") || "0m";
}

export function workload(data:ScheduleResponse, resource:Resource) {
  const open = resource==="RIDER" ? 9 : 6;
  const cells = Array.from({length:60}, (_,i)=>{
    const time = String(6+Math.floor(i/4)).padStart(2,"0")+String(i%4*15).padStart(2,"0");
    const slot = data.slots.find(s=>s.resource===resource && s.time.replace(":","")===time);
    return {time:time.slice(0,2)+":"+time.slice(2),kind:i<(open-6)*4?"off":slot?.kind || "free",step:slot?.step};
  });
  const booked = cells.filter(c=>c.kind==="order").length*15;
  const blocked = cells.filter(c=>c.kind==="outage").length*15;
  const available = (21-open)*60-blocked;
  return {cells,booked,blocked,available,percent:available?Math.round(100*booked/available):null};
}

export function impact(plan:DisruptionPlan) {
  const kept=plan.changes.filter(c=>c.outcome==="KEPT_PROMISE").length;
  const moved=plan.changes.filter(c=>c.outcome==="RESCHEDULED");
  const lost=plan.changes.filter(c=>c.outcome==="UNFULFILLABLE").length;
  const delay=moved.reduce((n,c)=>n+(c.new_due?Math.max(0,Date.parse(c.new_due)-Date.parse(c.promised_due))/60000:0),0);
  return {kept,moved:moved.length,lost,delay,contact:moved.length+lost};
}
