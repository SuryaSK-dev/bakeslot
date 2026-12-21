import {tabStore} from "./demo";
import { useEffect, useRef, useState } from "react";
import { AlertTriangle, ArrowRight, Bike, Check, ChefHat, ChevronRight, Clock3, Flame, Layers3, PackageCheck, Pause, Play, Plus, RotateCcw, ShieldCheck, Snowflake, X } from "lucide-react";
import { duration } from "./kitchenMetrics";
import { formatDateIST, getTomorrowDateIST } from "./utils";
import "./winter.css";
import {requestJson,ApiError} from "./api";

const units=["Baker","Oven","Rider"] as const;
type Unit=typeof units[number];
const icons={Baker:ChefHat,Oven:Flame,Rider:Bike};
const priorities=["Protect promises","Serve more orders","Reduce delays"];
const weather=["Clear","Festival traffic","Dense fog","Snow disruption"];
const modes=["baseline","separate","merged"] as const;
const descriptions=["Book in request order, one recipe at a time.","Serve earlier deadlines first on separate trays.","Share compatible trays and try exact times before later slots."];
const tabs=["Rush simulator","Kitchen twin","Recovery","Deliveries"];
const products=["Cocoa cupcakes","Berry cupcakes","Chocolate cake"];
type Config=Record<Unit,number>&{day:string;source:string;count:number;seed:number};
type Ticket={name:string;product:string;qty:number;due:number;separate:boolean};
type Order=Ticket&{id:string;value:number;trays:number};
type Task={unit:string|null;ids:string[];start:number;end:number;label:string};
type Plan={tasks:Task[];arrivals:Record<string,number>;mode:string;served:number;kept:number;missed:number;delay:number;delayed:number;worst:number;oven:number;value:number;shared:number;saved:number;runtime:number};
type Fault={unit:string;start:number;end:number;weather:string;priority:string};
type Run=Record<typeof modes[number],Plan>&{id:string;rev:number;extraCount:number;config:Config;orders:Order[];original:Plan;active:Plan;options:Plan[];incident:Fault|null;approved:boolean;choice:number;selected:number};
const time=(t:number)=>String(Math.floor(t/4)).padStart(2,"0")+":"+String((t%4)*15).padStart(2,"0");
const money=(n:number)=>"₹"+n.toLocaleString("en-IN");
const dayLabel=(d:string)=>formatDateIST(d+"T12:00:00+05:30");
const range=(a:number,b:number)=>Array.from({length:b-a+1},(_,i)=>a+i);
const shift=()=>new Date(Date.parse(getTomorrowDateIST())+3*86400000).toISOString().slice(0,10);
const defaults:Config={Baker:3,Oven:2,Rider:3,count:50,seed:24,source:"Generated",day:shift()};
const newTicket:Ticket={name:"",product:products[0],qty:6,due:72,separate:false};
const windows=(a=24,b=84)=>range(a,b).map(i=><option value={i} key={i}>{time(i)}</option>);
const machines=(c:Config)=>units.flatMap(k=>range(1,c[k]).map(n=>k+" "+n));
const rest=(r:Run)=>({unit:"Oven 1",start:56,end:68,weather:weather[1],priority:priorities[0],...r.incident});
const session="bakeslot-winter-session";
function find(r:Run,id:string){return r.orders.find(o=>o.id===id)!;}
function status(p:Plan,id:string,t:number){
  if(!p.arrivals[id]) return "No slot";
  if(t>=p.arrivals[id]) return "Delivered";
  const tasks=p.tasks.filter(x=>x.ids.includes(id));
  return tasks.find(x=>x.start<=t && x.end>t)?.label || (tasks[0]?.start<=t?"Waiting":"Scheduled");
}

async function send(payload:object,passcode:string):Promise<Run>{
  if(import.meta.env.MODE!=="emulator") return (await requestJson<Run>("/winter",passcode,{method:"POST",body:JSON.stringify(payload)})).data;
  const res=await fetch("/api/winter",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
  const data=await res.json();
  if(!res.ok)throw Error(data.message||"Could not run this scenario.");
  return data;
}

export function Winter({passcode,onUnauthorized}:{passcode:string;onUnauthorized:()=>void}){
  const [run,setRun]=useState<Run>();
  const [config,setConfig]=useState(defaults);
  const [tab,setTab]=useState(0);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [clock,tick]=useState(60);
  const [playing,play]=useState(false);
  const [unit,pick]=useState("Oven 1");
  const [focus,track]=useState("");
  const [fault,setFault]=useState<Fault>({unit:"Oven 1",start:56,end:68,weather:weather[1],priority:priorities[0]});
  const [ticket,edit]=useState(newTicket);
  const [extra,add]=useState<Ticket[]>([]);
  const [choice,choose]=useState(0);
  const [pending,confirm]=useState(false);
  const [filter,filterBy]=useState("All");
  const [query,search]=useState("");
  const init=useRef(false);
  function go(index:number){setTab(index);play(false);setError("");confirm(false);}
  function detail(id:string){track(id);filterBy("All");search("");go(3);}
  async function action(type:string,fields:object={}){
    if(busy)return;
    setBusy(true);setError("");
    try{
      const data=await send({action:type,id:run?.id,rev:run?.rev,...fields},passcode);
      setRun(data);setFault(rest(data));choose(data.selected??data.choice??0);confirm(false);
      if(type==="create"||type==="read"){
        tabStore.setItem(session,data.id);
        setConfig(data.config);pick("Oven 1");tick(60);play(false);track("");filterBy("All");search("");
        if(type==="read")add(data.orders.slice(data.orders.length-data.extraCount).map(({name,product,qty,due,separate})=>({name,product,qty,due,separate})));
      }
      if(type==="approve"){tick(24);go(3);filterBy(data.orders.some(o=>data.active.arrivals[o.id]!==data.original.arrivals[o.id])?"Changed":"All");search("");track("");}
    }catch(err){if(err instanceof ApiError && err.status===401)onUnauthorized();setError(err instanceof Error?err.message:"Unable to reach the kitchen.");}
    finally{setBusy(false);}
  }
  useEffect(()=>{
    if(init.current)return;
    init.current=true;
    const id=tabStore.getItem(session);
    if(id)void action("read",{id});
    else void action("create",{config,extra});
  },[]);
  useEffect(()=>{
    if(!playing)return;
    if(clock===84){play(false);return;}
    const timer=setTimeout(()=>tick(clock+1),750);
    return ()=>clearTimeout(timer);
  },[playing,clock]);
  if(!run)return <section className="winter"><h2>{error||"Scheduling the festive rush…"}</h2>
    {error&&<button onClick={()=>action("create",{config,extra})}>Start a new run</button>}</section>;
  const r=run, p=r.active, c=r.config;
  const selected=r.options[choice];
  const dirty=!r.incident || (Object.keys(fault) as (keyof Fault)[]).some(k=>r.incident?.[k]!==fault[k]);
  const visible=r.orders.filter(o=>{
    const due=p.arrivals[o.id],before=r.original.arrivals[o.id];
    return (filter==="All"|| (filter==="Changed" && before!==due) || (filter==="No slot" && !due) ||
      (filter==="Late" && due>o.due)) && [o.id,o.product,o.name].join(" ").toLowerCase().includes(query.toLowerCase());
  });
  const current=visible.find(o=>o.id===focus)||visible[0];
  const tool=<div className="replay"><button aria-label={playing?"Pause clock":"Play clock"} onClick={()=>{if(clock===84)tick(24);play(!playing);}}>{playing?<Pause size={16}/>:<Play size={16}/>}</button>
    <strong>{time(clock)}</strong><input type="range" aria-label="Replay time" min={24} max={84} value={clock} onChange={e=>{play(false);tick(+e.target.value);}}/>
    <span>{Object.values(p.arrivals).filter(v=>v<=clock).length} / {p.served} delivered</span></div>;
  function inject(name:string){
    const start=Math.max(name.startsWith("Rider")?36:24,Math.min(80,clock));
    setFault({...fault,unit:name,start,end:start+4});go(2);
  }
  return <section className="winter">
    <div className="winter-hero">
      <div><small><Snowflake size={16}/> {r.approved?"Approved simulation":"Winter planning studio"}</small>
        <h1>Festival rush</h1>
        <p>{dayLabel(c.day)} · {r.orders.length} requests · {c.source==="Bookings"?"Booking copy":c.source==="Manual"?"Custom workload":"Generated workload"} · IST</p>
      </div>
      <div className="snow-scene" aria-hidden="true">
        <svg viewBox="0 0 420 160">
          <circle cx="305" cy="56" r="36" fill="#f8dfa6"/>
          <path d="M0 150L112 52L148 88L204 32L313 122L370 66L420 102V160H0" fill="#477969"/>
          <path d="M82 78L112 52L137 78L112 68L104 76L102 68ZM166 70L204 32L254 73L207 51L199 60L197 51Z" fill="#d7e5df"/>
          <path d="M0 151Q110 81 214 113T420 97V160H0" fill="#8fb8a5"/>
          {[72,116,310,336,388].map((x,i)=><path key={x} transform={"translate("+x+" "+(120+i%2*12)+") scale("+(1+i%3*.28)+")"} d="M0 -54L-12 -29H-7L-19 -10H-12L-24 6H24L12 -10H19L7 -29H12Z" fill="#133e36"/>)}
          <path d="M129 139V97L161 67H248L277 97V139Z" fill="#ba7351"/>
          <path d="M161 67H249L281 99H191Z" fill="#733f32"/>
          <path d="M123 99L161 65H249L283 98" stroke="#fffcf1" strokeWidth="7" fill="none"/>
          {[141,200,227,254].map(x=><rect key={x} x={x} y={105} width="14" height="20" rx="2" fill="#ffdf93"/>)}
          <path d="M162 139V110H180V139" fill="#194b40"/>
          <path d="M0 160Q140 120 220 136T420 113V160Z" fill="#e9f1e9"/>
          {range(0,48).map(i=><circle key={i} cx={(i*157+19)%417} cy={(i*i*13+7*i+9)%145} r={i%3===0?1.8:1} fill="white" opacity=".78"/>)}
        </svg>
      </div>
    </div>
    <div className="winter-tabs">{tabs.map((title,i)=><button key={title} disabled={busy} aria-pressed={i===tab} onClick={()=>go(i)}><span>0{i+1}</span>{title}</button>)}</div>
    {error&&<p role="alert">{error}</p>}
    <div className="run-stats">{[[r.orders.length,"Requests"],[p.served,"Scheduled"],[r.orders.filter(o=>p.arrivals[o.id]===o.due).length,"At requested time"],[duration(p.saved),"Oven time saved"],[money(p.value),"Menu value scheduled"]].map(([v,k])=><div key={k}><small>{k}</small><b>{v}</b></div>)}</div>
    {tab===0&&<div className="studio-grid">
      <div className="w-card controls">
        <h2>Build a rush</h2>
        <label>Workload<select value={config.source} onChange={e=>setConfig({...config,source:e.target.value})}>
          <option value="Generated">Generated requests</option><option value="Bookings">Import kitchen bookings</option><option value="Manual">My requests only</option></select></label>
        <label>Kitchen date<input type="date" value={config.day} onChange={e=>setConfig({...config,day:e.target.value})}/></label>
        {config.source==="Generated"?<><label>Requests · {config.count}<input type="range" min={1} max={60} value={config.count} onChange={e=>setConfig({...config,count:+e.target.value})}/></label>
          <label>Repeatable seed<input type="number" min={1} max={99999} value={config.seed||""} onChange={e=>setConfig({...config,seed:+e.target.value})}/></label></>:
        <p>{config.source==="Bookings"?"Copies confirmed demand for this date into a fresh simulation. Existing assignments and outages stay in the original kitchen.":"Add at least one request below."}</p>}
        <div className="staff">{units.map(k=><label key={k}>{k}s<select value={config[k]} onChange={e=>setConfig({...config,[k]:+e.target.value})}>{range(1,4).map(i=><option key={i}>{i}</option>)}</select></label>)}</div>
        <details><summary><Plus size={16}/> Add a request ({extra.length})</summary>
          <form onSubmit={e=>{e.preventDefault();add([...extra,ticket]);edit(newTicket);}}>
            <label>Customer alias<input required maxLength={60} value={ticket.name} onChange={e=>edit({...ticket,name:e.target.value})}/></label>
            <label>Product<select value={ticket.product} onChange={e=>edit({...ticket,product:e.target.value})}>{products.map(x=><option key={x}>{x}</option>)}</select></label>
            <div className="staff"><label>Quantity<input type="number" min={1} required max={ticket.product===products[2]?6:72} value={ticket.qty||""} onChange={e=>edit({...ticket,qty:+e.target.value})}/></label>
            <label>Due<select value={ticket.due} onChange={e=>edit({...ticket,due:+e.target.value})}>{windows(38)}</select></label></div>
            <label className="check"><input type="checkbox" checked={ticket.separate} onChange={e=>edit({...ticket,separate:e.target.checked})}/> Keep on separate trays</label>
            <button>Add to workload</button>
          </form>
          {extra.map((x,i)=><button key={i} onClick={()=>add(extra.filter((_,j)=>i!==j))}>{x.name} · {x.qty} at {time(x.due)} <X size={13}/></button>)}
        </details>
        <button className="w-main" disabled={busy} onClick={()=>action("create",{config,extra})}><RotateCcw size={16}/> {busy?"Computing…":"Run comparison"}</button>
        <p>Up to 60 requests including additions. A new run replaces this simulation.</p>
      </div>
      <div className="w-stack">
        <div className="w-card">
          <div className="w-head"><h2>Strategy comparison</h2><small>Same demand · {c.seed} seed</small></div>
          <p>Compare delivery commitments and total delay. Unscheduled orders are counted separately.</p>
          {modes.map(key=>{
            const x=r[key];const active=x.mode===r.original.mode;
            return <button className="method" aria-pressed={active} key={key} disabled={busy||r.approved||active} onClick={()=>action("select",{choice:key})}>
              <div className="w-head"><strong>{x.mode} {active&&<Check size={16}/>}</strong><b>{x.served} / {r.orders.length} scheduled</b></div>
              <span>{descriptions[modes.indexOf(key)]}</span>
              <div className="ribbon"><i style={{width:x.kept/r.orders.length*100+"%"}}/><i style={{width:x.delayed/r.orders.length*100+"%"}}/></div>
              <div className="method-data"><span>{x.kept} on time</span><span>{x.delayed} late</span><span>{x.missed} no slot</span><span>{duration(x.delay)} delay</span><span>{x.runtime} ms</span></div>
            </button>;
          })}
          <p>Initial pick prioritises fulfilment, then on-time arrivals, then delay and oven use. Select another method to restart recovery from that plan.</p>
          <button className="w-main" onClick={()=>go(1)}>Inspect kitchen twin <ArrowRight size={16}/></button>
        </div>
        <div className="w-card"><h2><Layers3 size={22}/> Tray optimisation</h2>
          <p>The tray-sharing run combined {r.merged.shared} batches and avoided {duration(r.merged.saved)} of baking for those same orders. Only matching cupcake recipes within one hour share a 12-piece tray. Each delivery stays separate.</p>
          <details><summary>Inspect shared trays</summary>
            {!r.merged.shared&&<p>No compatible groups could share a tray.</p>}
            {r.merged.tasks.filter(t=>t.label==="Bake"&&t.ids.length>1).map(t=><div className="batch" key={t.ids[0]}><b>{time(t.start)} · {t.unit} · {find(r,t.ids[0]).product}</b><span>{t.ids.map(id=>id+" × "+find(r,id).qty).join(" + ")} · {t.ids.reduce((n,id)=>n+find(r,id).qty,0)}/12</span></div>)}
          </details>
        </div>
      </div>
    </div>}
    {tab===1&&<div className="w-card twin">
      <div className="w-head"><h2>Digital kitchen twin</h2><small>{p.mode} · Simulation</small></div>
      <p>Scrub the shift or play at 15 simulated minutes per tick. Select a resource to inspect its work.</p>
      {tool}
      <div className="twin-axis"><span/>{["06","09","12","15","18","21"].map(s=><span key={s}>{s}:00</span>)}</div>
      {machines(c).map(name=>{
        const k=name.split(" ")[0] as Unit, Icon=icons[k];
        const tasks=p.tasks.filter(t=>t.unit===name), current=tasks.find(t=>t.start<=clock&&clock<t.end);
        return <button key={name} className="machine" aria-pressed={unit===name} onClick={()=>pick(name)}>
          <span><Icon size={18}/>{name}<small>{current?.label||(clock===84||k==="Rider"&&clock<36?"Off duty":"Ready")}</small></span>
          <div className="rail">{tasks.map(t=><i key={t.start} className={t.label} title={t.label+" "+time(t.start)+"–"+time(t.end)} style={{left:(t.start-24)/60*100+"%",width:(t.end-t.start)/60*100+"%"}}/>)}<b style={{left:(clock-24)/60*100+"%"}}/></div>
        </button>;
      })}
      <div className="key">{["Prep","Bake","Decorate","Ride","Outage"].map(k=><span key={k}><i className={k}/>{k}</span>)}</div>
      <div className="w-head"><h2>{unit}</h2>{!r.approved&&<button onClick={()=>inject(unit)}><AlertTriangle size={15}/> Simulate outage</button>}</div>
      {!p.tasks.some(t=>t.unit===unit)&&<p>Nothing assigned to this resource.</p>}
      <div className="jobs">{p.tasks.filter(t=>t.unit===unit).map(t=><div key={t.start} data-now={t.start<=clock&&clock<t.end}>
        <strong>{time(t.start)} – {time(t.end)}</strong><span>{t.label} {t.start<=clock&&clock<t.end?"· "+duration((t.end-clock)*15)+" left":""}</span>
        <div>{t.ids.map(id=><button key={id} onClick={()=>detail(id)}>{id} · {find(r,id).qty} pcs <ChevronRight size={14}/></button>)}</div>
      </div>)}</div>
    </div>}
    {tab===2&&<div className="studio-grid">
      <div className="w-card controls"><h2>Winter conditions</h2>
        <p>Plan before production starts. The playback clock only visualises a plan.</p>
        <fieldset disabled={busy||r.approved}>
          <label>Unavailable resource<select value={fault.unit} onChange={e=>setFault({...fault,unit:e.target.value})}><option value="">Weather only</option>{machines(c).map(x=><option key={x}>{x}</option>)}</select></label>
          {fault.unit&&<div className="staff"><label>From<select value={fault.start} onChange={e=>setFault({...fault,start:+e.target.value,end:Math.max(fault.end,+e.target.value+1)})}>{windows(24,83)}</select></label>
            <label>Until<select value={fault.end} onChange={e=>setFault({...fault,end:+e.target.value})}>{windows(fault.start+1)}</select></label></div>}
          <label>Travel conditions<select value={fault.weather} onChange={e=>setFault({...fault,weather:e.target.value})}>{weather.map(w=><option key={w}>{w}</option>)}</select></label>
          <div className="buffer"><Snowflake size={18}/><div><b>{30+15*weather.indexOf(fault.weather)} min per trip</b><p>30 min base + {15*weather.indexOf(fault.weather)} min buffer. Scenario assumption for every ride, not a forecast.</p></div></div>
          <label>Recovery objective<select value={fault.priority} onChange={e=>setFault({...fault,priority:e.target.value})}>{priorities.map(x=><option key={x}>{x}</option>)}</select></label>
          <button className="w-main" onClick={()=>{confirm(false);void action("preview",{incident:fault});}}>Compare recovery plans</button>
        </fieldset>
        {r.approved&&<button onClick={()=>go(0)}>Start another simulation</button>}
      </div>
      <div className="w-card"><h2>Recovery planner</h2>
        {!selected||dirty?<><p>Compare three ways to reassign {r.original.served} scheduled orders. {r.original.missed} requests without an initial slot are outside the recovery set.</p>
          {priorities.map((x,i)=><div className="strategy" key={x}><b>0{i+1} · {x}</b><p>{["Keep unaffected assignments and try original deadlines first.","Prioritise small batches and shared trays to fit more work.","Work back from closing time to protect tight delivery windows."][i]}</p></div>)}</>:
          <><p>{r.approved?"Applied to this simulation.":"Review before approving."} Results compare with scheduled times before disruption. Only the best of these three heuristics is recommended.</p>
          {r.options.map((x,i)=><button key={x.mode} className="method" aria-pressed={choice===i} disabled={busy||r.approved} onClick={()=>{choose(i);confirm(false);}}>
            <div className="w-head"><strong>{x.mode}</strong><small>{i===r.choice?"Recommended":choice===i?"Selected":""}</small></div>
            <div className="method-data"><span>{x.kept} kept</span><span>{x.delayed} later</span><span>{x.missed} lost</span><span>{duration(x.delay)} delay</span><span>{duration(x.worst)} worst</span></div>
          </button>)}
          <p>{priorities[priorities.indexOf(fault.priority)]} ranks by {["most times kept, then fewer lost orders and less delay","fewest lost orders, then most times kept and less delay","fewest lost orders, then least total delay and shortest worst delay"][priorities.indexOf(fault.priority)]}.</p>
          <h3>{selected.missed+selected.delayed} orders need contact</h3>
          <div className="changes">{r.orders.filter(o=>r.original.arrivals[o.id]!==selected.arrivals[o.id]).map(o=><div key={o.id}><b>{o.id} · {o.name}</b><span>{time(r.original.arrivals[o.id])} → {selected.arrivals[o.id]?time(selected.arrivals[o.id]):"No slot"}</span></div>)}</div>
          {r.approved?<button className="w-main" onClick={()=>go(3)}>View approved schedule</button>:pending?<div className="confirm"><p>Apply {selected.mode} to this simulation? {selected.missed} orders will lose their slot. No messages will be sent.</p>
            <button className="w-main" disabled={busy} onClick={()=>action("approve",{choice})}>Confirm and update deliveries</button><button onClick={()=>confirm(false)}>Cancel</button></div>:
            <button className="w-main" disabled={busy} onClick={()=>confirm(true)}><ShieldCheck size={17}/> Approve selected plan</button>}
          </>}
      </div>
    </div>}
    {tab===3&&<section className="w-card"><div className="w-head"><h2>Delivery tracker</h2><small>{r.approved?"Recovery applied":"Original schedule"}</small></div>
      {tool}
      <div className="filter"><input aria-label="Search orders" placeholder="Find a guest, product or ID" value={query} onChange={e=>search(e.target.value)}/>
        <select aria-label="Order filter" value={filter} onChange={e=>filterBy(e.target.value)}>{["All","Changed","Late","No slot"].map(s=><option key={s}>{s}</option>)}</select></div>
      <div className="delivery-layout">
        <div className="ticket-list">{visible.map(o=><button key={o.id} aria-pressed={o.id===current?.id} onClick={()=>track(o.id)}><span><b>{o.id} · {o.name}</b><small>{o.qty} × {o.product}</small></span><strong>{p.arrivals[o.id]?time(p.arrivals[o.id]):"No slot"}</strong></button>)}</div>
        {current?<OrderView order={current} run={r} clock={clock}/>:<p>No matching requests. Try All.</p>}
      </div>
    </section>}
    <p className="lab-note"><Clock3 size={14}/> One simulated day · No live reservations, payments or messages · Simulated weather and resource activity.</p>
  </section>;
}

function OrderView({order:o,run:r,clock}:{order:Order;run:Run;clock:number}){
  const plan=r.active, due=plan.arrivals[o.id], old=r.original.arrivals[o.id];
  return <article className="order-view"><small>{o.id} · {o.name}</small>
    <h2>{o.qty} × {o.product}</h2><strong>{status(plan,o.id,clock)} · {o.value?money(o.value):"Legacy price unknown"}</strong>
    <div className="promise"><span>Requested<b>{time(o.due)}</b></span><span>Initial<b>{old?time(old):"—"}</b></span><span>Current<b>{due?time(due):"—"}</b></span></div>
    {plan.tasks.filter(t=>t.ids.includes(o.id)).map(t=><div className="track-row" key={t.label}>
      <span>{t.label} · {t.unit||"Rest"}{t.ids.length>1?" · Shared":""}</span><b>{time(t.start)} – {time(t.end)}</b>
    </div>)}
    <div className="dispatch"><PackageCheck size={20}/><small>Customer update · Draft</small>
      <p>{!due?"We could not find a delivery slot for your "+o.product+". Please contact us to arrange another time.":clock>=due?"Your "+o.product+" order has been delivered.":old!==due?"Your "+o.product+" delivery has moved from "+time(old)+" to "+time(due)+" on "+dayLabel(r.config.day)+". Does that work for you?":"Your "+o.product+" delivery is scheduled for "+time(due)+" on "+dayLabel(r.config.day)+"."}</p></div>
  </article>;
}
