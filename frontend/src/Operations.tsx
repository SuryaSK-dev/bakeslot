import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, Bike, CalendarDays, ChefHat, ChevronLeft, ChevronRight, Clock3, Flame, RefreshCw, ShieldAlert, X } from "lucide-react";
import { fetchSchedule } from "./api";
import type { Order } from "./Desk";
import type { ScheduleResponse } from "./types";
import { duration, workload } from "./kitchenMetrics";
import { formatDateIST, formatTimeIST, formatProductName } from "./utils";
import { DisruptionPanel } from "./components/DisruptionPanel";
import "./operations.css";

const resources = [
  ["BAKER","Baker",ChefHat],["OVEN","Oven",Flame],["RIDER","Rider",Bike]
] as const;
const today = ()=>new Date(Date.now()+330*60000).toISOString().slice(0,10);
const label = (day:string)=>formatDateIST(day+"T12:00:00+05:30");
const noop = ()=>{};

export function Evidence({order}:{order:Order}) {
  const info=order.evidence;
  if(!info) return null;
  return <section className="evidence">
    <small>Requested time · {formatTimeIST(order.requested)} IST</small>
    <h3>How the kitchen checked this order</h3>
    <p>{info.reason}</p>
    {info.checks.map(c=><div key={c.label}><span>{c.label} · {duration(c.minutes)}</span><b data-state={c.state}>{c.state}</b></div>)}
    <p>We work backwards from delivery and stop at the first conflict. Cooling adds {duration(info.cooling)} without occupying the oven or baker.</p>
    {order.plan && order.plan.due!==order.requested && <p><strong>First fit found</strong> · {formatDateIST(order.plan.due)}, {formatTimeIST(order.plan.due)} · {duration((Date.parse(order.plan.due)-Date.parse(order.requested))/60000)} later</p>}
  </section>;
}

type Props={passcode:string;orders:Order[];day:string;chooseDay:(value:string)=>void;
  inbox:(id:string)=>void;openBoard:(date:string)=>void;refresh:()=>void};
export function Operations({passcode,orders,day,chooseDay,inbox,openBoard,refresh}:Props) {
  const [schedule,setSchedule]=useState<ScheduleResponse|null>(null);
  const [error,setError]=useState(false);
  const [epoch,reload]=useState(0);
  const [stamp,stampAt]=useState(0);
  const [meta,setMeta]=useState<{practice?:string;archive?:string[]}>({});
  const modal=useRef<HTMLDialogElement>(null);
  const [visible,display]=useState(false);
  const [message,notify]=useState("");
  useEffect(()=>{
    if(import.meta.env.MODE==="emulator") void fetch("/api/review").then(r=>r.json()).then(setMeta).catch(noop);
  },[]);
  useEffect(()=>{
    let active=true, pending=false;
    async function load(){
      if(pending || document.hidden) return;
      pending=true;
      try{
        const value=await fetchSchedule(day,passcode);
        if(active){setSchedule(value); stampAt(Date.now()); setError(false);}
      }catch{if(active)setError(true);}
      finally{pending=false;}
    }
    void load();
    const id=setInterval(load,15000);
    document.addEventListener("visibilitychange",load);
    return ()=>{active=false;clearInterval(id);document.removeEventListener("visibilitychange",load);};
  },[day,passcode,epoch]);
  const data=schedule?.date===day?schedule:null;
  const archive=meta.archive?.includes(day);
  const previous=day<today();
  const confirmed=(data?.orders||[]).filter(o=>o.status==="Confirmed");
  const delivered=(data?.orders||[]).filter(o=>o.status==="Delivered").length;
  const review=orders.filter(o=>o.requested.startsWith(day)&&o.status==="Review");
  const offers=orders.filter(o=>o.requested.startsWith(day)&&o.status==="Time offered");
  const risks=(data?.orders||[]).filter(o=>["AtRisk","Unfulfillable"].includes(o.status));
  const tasks=confirmed.flatMap(o=>o.steps.map(s=>({...s,product:o.product,id:o.order_id})))
    .sort((a,b)=>a.start.localeCompare(b.start)).filter(s=>previous||Date.parse(s.end)>stamp);
  const next=tasks[0];
  const shift=(n:number)=>chooseDay(new Date(Date.parse(day)+86400000*n).toISOString().slice(0,10));
  const update=()=>{reload(n=>n+1);refresh();};
  return <section className="ops">
    <div className="ops-title">
      <div><small>Production overview · IST</small><h1>Kitchen operations</h1></div>
      <div className="date-tools">
        <button aria-label="Previous day" onClick={()=>shift(-1)}><ChevronLeft/></button>
        <input aria-label="Operations date" type="date" value={day} onChange={e=>{if(e.target.value)chooseDay(e.target.value);}}/>
        <button aria-label="Next day" onClick={()=>shift(1)}><ChevronRight/></button>
        <button aria-label="Refresh operations" onClick={update}><RefreshCw size={17}/></button>
      </div>
    </div>
    <div className="op-links">
      <button onClick={()=>chooseDay(today())}>Today</button>
      {meta.archive?.map(date=><button key={date} aria-pressed={date===day} onClick={()=>chooseDay(date)}>AWS snapshot · {label(date)}</button>)}
      {meta.practice && <button aria-pressed={day===meta.practice} onClick={()=>chooseDay(meta.practice!)}>Practice · {label(meta.practice)}</button>}
      <span>{archive?"Anonymized historical bookings":meta.practice?"Local data only":"Kitchen schedule"}{data && " · Read "+formatTimeIST(new Date(stamp).toISOString())}</span>
    </div>
    {error && <p role="alert">Could not refresh the schedule. {data && "Showing the last successful read."} Use refresh to retry.</p>}
    {!data && !error && <p role="status">Loading bookings…</p>}
    {data && <>
      <div className="metrics">
        <div><small>Confirmed</small><b>{confirmed.length}</b><span>{delivered} marked delivered</span></div>
        <div><small>To review</small><b>{review.length}</b><span>{offers.length} awaiting a reply</span></div>
        <div><small>At risk</small><b>{risks.length}</b><span>Flagged or without a slot</span></div>
        <div><small>Downtime</small><b>{duration(data.slots.filter(s=>s.kind==="outage").length*15)}</b><span>Across all resources</span></div>
      </div>
      <div className="op-grid">
        <section className="op-paper">
          <div className="op-head"><h2>Kitchen capacity</h2><button onClick={()=>openBoard(day)}>Timeline <ArrowUpRight size={16}/></button></div>
          <div className="legend"><span>Booked</span><span>Available</span><span>Outage</span><span>Off duty</span></div>
          {resources.map(([key,name,Icon])=>{
            const load=workload(data,key);
            return <div className="lane" key={key}>
              <div><Icon size={17}/><strong>{name}</strong><span>{duration(load.booked)} / {duration(load.available)}</span><b>{load.percent===null?"Closed":load.percent+"%"}</b></div>
              <div className="cells" aria-hidden="true">{load.cells.map(c=><i key={c.time} className={c.kind} title={c.time+" · "+(c.step||c.kind)}/>)}</div>
            </div>;
          })}
          <div className="axis">{["06","09","12","15","18","21"].map(t=><span key={t}>{t}:00</span>)}</div>
          <p>Booked time as a share of shift hours after outages. Each block is 15 minutes.</p>
        </section>
        <aside className="focus-card">
          <small><Clock3 size={16}/> {previous?"First scheduled task":next && Date.parse(next.start)<=stamp?"Scheduled now":"Next scheduled task"}</small>
          <h2>{next?formatTimeIST(next.start):"No tasks"}</h2>
          <strong>{next?formatProductName(next.product):"No work scheduled in this window."}</strong>
          {next && <p>{formatProductName(next.step)} · {next.resource.toLowerCase()} · until {formatTimeIST(next.end)}</p>}
          <div className="focus-bottom">
            {review.length>0 && <button onClick={()=>inbox(review[0].id)}>Review {review.length} {review.length===1?"request":"requests"} <ArrowUpRight size={17}/></button>}
            {!previous && <button className="outage-action" onClick={()=>{notify("");display(true);modal.current?.showModal();}}><ShieldAlert size={18}/> Plan for an outage</button>}
            {previous && <p>Historical schedule. Completion depends on recorded status.</p>}
          </div>
        </aside>
      </div>
      <div className="op-grid">
        <section className="op-paper">
          <div className="op-head"><h2>Delivery book</h2><CalendarDays size={20}/></div>
          {!data.orders.length && <p>No deliveries booked for {label(day)}.</p>}
          {data.orders.map(o=>{
            const row=orders.find(r=>r.id===o.order_id);
            return <details key={o.order_id} className="booking">
              <summary><time>{formatTimeIST(o.due)}</time><strong>{formatProductName(o.product)}</strong><span>{row?.status||o.status}</span></summary>
              {o.status==="Unfulfillable"?<p>No replacement slot was available.</p>:<>
                <p>For {formatTimeIST(o.due)} delivery, dispatch starts at {formatTimeIST(o.schedule.ride.start)}. The oven finishes {duration((Date.parse(o.schedule.decorate.start)-Date.parse(o.schedule.bake.end))/60000)} before decorating.</p>
                {o.steps.map(s=><div key={s.step}><span>{formatProductName(s.step)}</span><span>{formatTimeIST(s.start)} – {formatTimeIST(s.end)}</span></div>)}
              </>}
              {row && <button onClick={()=>inbox(row.id)}>Open in inbox</button>}
            </details>;
          })}
        </section>
        <section className="op-paper"><h2>{previous?"Scheduled work":"Work queue"}</h2>
          {!tasks.length && <p>No remaining scheduled tasks.</p>}
          {tasks.map(t=><div key={t.id+t.step} className="task"><time>{t.start.slice(11,16)}</time>
            <div><strong>{formatProductName(t.step)}</strong><p>{formatProductName(t.product)}</p></div></div>)}
        </section>
      </div>
      <dialog ref={modal} className="recovery-modal" onClose={()=>display(false)} aria-label="Outage recovery">
        <button aria-label="Close recovery" onClick={()=>modal.current?.close()}><X size={18}/></button>
        {message && <p role="status">{message}</p>}
        {visible && <DisruptionPanel selectedDate={day} passcode={passcode} orders={data.orders}
          onPreviewChange={noop} onPlanApproved={update} onNotify={notify}/>}
      </dialog>
    </>}
  </section>;
}
