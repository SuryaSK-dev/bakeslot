import type { DisruptionPlan } from "./types";
import { duration, impact } from "./kitchenMetrics";
import { useEffect, useRef } from "react";

export function Impact({plan}:{plan:DisruptionPlan}) {
  const stats=impact(plan);
  const section=useRef<HTMLElement>(null);
  useEffect(()=>{
    if(section.current?.closest("dialog")) section.current.scrollIntoView({block:"start"});
  },[plan.plan_id,plan.status]);
  return <section ref={section} className="impact" aria-label="Recovery impact">
    <strong>Recovery impact</strong>
    <div>{[[stats.kept,"Time kept"],[stats.moved,"Rescheduled"],[stats.lost,"No slot"]].map(([n,text])=>
      <span key={text}><b>{n}</b>{text}</span>)}</div>
    <p>{stats.contact===1 ? "1 order needs follow-up. " : stats.contact ? stats.contact+" orders need follow-up. " : "No delivery changes. "}
      {stats.moved>0 && duration(stats.delay)+" total delay across rescheduled orders."}</p>
    {stats.lost>0 && <p>Contact the bakery team about orders with no slot. These are excluded from the delay total.</p>}
    <small>Based on affected bookings only · {plan.status==="Approved"?"Applied":"Preview only"}</small>
  </section>;
}
