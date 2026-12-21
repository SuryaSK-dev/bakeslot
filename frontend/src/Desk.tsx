import {guest,tabStore} from "./demo";
import {DemoInvite,NextStep} from "./Guest";
import {Practice} from "./Practice";
import {accounts,login,Assistant,Watch,Followup} from "./Promise";
import { Evidence, Operations } from "./Operations";
import { LayoutDashboard, Snowflake } from "lucide-react";
import { Winter } from "./Winter";
import { useEffect, useRef, useState } from "react";
import App from "./App";
import { ApiError, requestJson } from "./api";
import { ArrowRight, CakeSlice, ChefHat, Check, ClipboardList, PackageCheck, ShoppingBag } from "lucide-react";
import "@fontsource/inter/400.css";
import "@fontsource/inter/500.css";
import "@fontsource/instrument-serif/400.css";
import "./index.css";
import "./desk.css";
import { BakeSlotMark } from "./components/BakeSlotMark";
import { buildTimeOptions, formatDateIST, formatTimeIST, getTomorrowDateIST } from "./utils";

type Plan = {due:string; reason:string; steps:{start:string; end:string; label:string; resource:string|null}[]};
export type Order = {attention?:[string,string];followup?:string;evidence?:{reason:string;cooling:number;checks:{label:string;minutes:number;state:string}[]};rev?:number; version?:number; id:string; name:string; address:string; note:string; product:string; qty:number; trays:number;
  requested:string; total:number; status:string; plan:Plan|null; history:string[]};
import {menu} from "./orderModel";
const tabs = ["Order", "My orders", "Bakery inbox","Operations","Winter lab"];
const icons = [ShoppingBag, PackageCheck, ChefHat, LayoutDashboard, Snowflake];
const owner = guest ? crypto.randomUUID() : localStorage.getItem("desk-owner") || crypto.randomUUID();
if(!guest) localStorage.setItem("desk-owner", owner);
const money = (v:number) => "₹" + v.toLocaleString("en-IN");
const when = (iso:string) => formatDateIST(iso) + " · " + formatTimeIST(iso);
const next:Record<string,string> = {"Confirmed":"Start production","In production":"Mark packed","Packed":"Dispatch order","Out for delivery":"Mark delivered"};

export function Desk({integrated=false}:{integrated?:boolean}) {
  const emulator = import.meta.env.MODE === "emulator";
  const [passcode, setPasscode] = useState(emulator || guest ? "Local" : "");
  const [staff,setStaff]=useState(!accounts);
  const [replacement,replacePassword]=useState("");
  const [email,setEmail]=useState("");
  const form=useRef<HTMLFormElement>(null);
  const [board, showBoard] = useState(false);
  const [boardDate, setBoardDate] = useState("");
  const [draft, setDraft] = useState("");
  const locked = integrated && !passcode;
  function openBoard(day:string) {
    serial.current++;
    setBoardDate(day);
    showBoard(true);
    window.scrollTo(0,0);
  }
  const [tab, switchTab] = useState(integrated && location.hash==="#winter"?4:integrated && location.hash==="#operations"?3:location.hash==="#bakery"?2:location.hash==="#tracking"?1:0);
  const [day,chooseDay]=useState(()=>{
    const date=new URLSearchParams(location.search).get("day");
    return date && /^\d{4}-\d\d-\d\d$/.test(date) && Number.isFinite(Date.parse(date))
      ? date : new Date(Date.now()+330*60000).toISOString().slice(0,10);
  });
  const [orders, setOrders] = useState<Order[]>([]);
  const [selected, select] = useState("");
  const [product, choose] = useState(menu[0]);
  const [qty, quantity] = useState(24);
  const [busy, lock] = useState(false);
  const [error, warn] = useState("");
  const [connected, online] = useState(false);
  const key = useRef(tabStore.getItem("pending-request")||crypto.randomUUID());
  const serial = useRef(0);
  const baker = tab >= 2;
  const current = orders.find(o=>o.id===selected) || orders[0];
  const count = Math.ceil(qty/product.capacity);
  const tomorrow = getTomorrowDateIST();
  const christmas = tomorrow.slice(0,4)+"-12-24";
  const date = !guest && christmas >= tomorrow && (Date.parse(christmas)-Date.parse(tomorrow)) < 14*86400000 ? christmas : tomorrow;

  function go(t:number, id="") {
    serial.current++;
    if(guest && t===3 && current) chooseDay((current.plan?.due || current.requested).slice(0,10));
    switchTab(t);
    select(id);
    warn("");
    if(t!==tab) setOrders([]);
    history.replaceState(null,"",["#order","#tracking","#bakery","#operations","#winter"][t]);
    window.scrollTo(0,0);
  }

  async function request(action="list", payload:Record<string,unknown>={}) {
    const version = ++serial.current;
    if(action!=="list"){lock(true); warn("");}
    try {
      const body = JSON.stringify({action,owner,view:baker?"baker":"customer",...payload});
      let result:Order[];
      if(integrated){
        const response=await requestJson<{orders:Order[]}>("/desk", passcode, {method:"POST",body});
        result=response.data.orders;
      }else{
        const response=await fetch("/desk",{method:"POST",headers:{"Content-Type":"application/json"},body});
        const value=await response.json();
        if(!response.ok) throw new ApiError(response.status,"LOCAL",value.error);
        result=value;
      }
      // A slow poll can finish after a tab switch or booking action. Only the
      // newest response belongs to the desk the user is looking at now.
      if(version!==serial.current) return;
      online(true);
      setOrders(result);
      if(action==="list" && !baker && result.some(o=>o.id===key.current)){
        // The server may have saved the order even if its reply was lost.
        // Reopen the matching request before allocating the next submission ID.
        const recovered=key.current;
        tabStore.removeItem("pending-request");
        key.current=crypto.randomUUID();
        go(1,recovered);
        setOrders(result);
      }
      if(action==="submit"){
        const id = key.current;
        tabStore.removeItem("pending-request");
        key.current=crypto.randomUUID();
        go(1,id);
        setOrders(result);
      }
    } catch (err) {
      if(version!==serial.current) return;
      if(err instanceof ApiError && err.status===401) {
        setPasscode(""); setOrders([]); warn(accounts?"Session expired. Sign in again.":"Check the demo passcode and try again.");
      } else if(err instanceof ApiError && err.status) {
        warn(err.message);
        online(err.status===409);
      } else online(false);
    } finally {
      if(action!=="list") lock(false);
    }
  }
  useEffect(()=>{
    if(busy || locked || board || tab===4) return;
    void request();
    if(tab===0) return;
    const timer = window.setInterval(()=>{if(!document.hidden) void request();},integrated?5000:2500);
    return ()=>window.clearInterval(timer);
  },[tab,busy,passcode,board,locked]);

  function act(action:string) {
    void request(action,{id:current.id,status:current.status,plan:current.plan,rev:current.rev,version:current.version});
  }
  const plan = current?.plan;
  const review = current?.status==="Review";
  const offered = current?.status==="Time offered";
  const changed = plan && current.requested!==plan.due;
  const actionable = !busy && connected;
  if(board && !locked && staff) return <App passcode={passcode} setPasscode={setPasscode} initialDate={boardDate}
    backLabel={tab===3?"Operations":"Bakery inbox"} onBack={()=>{showBoard(false);go(tab===3?3:2,selected);}}/>;
  if(locked) return <div className="desk"><main className={accounts?"entry-shell":""}><div className="intro"><div className="logo"><BakeSlotMark/> BakeSlot</div></div>
    <div className={accounts?"entry-pair":""}>{accounts&&<DemoInvite/>}
    <form className="paper" onSubmit={async e=>{
        e.preventDefault();warn("");
        if(!accounts){setPasscode(draft.trim());setDraft("");return;}
        lock(true);
        try{
          const token=await login(email,draft,replacement);
          const {data}=await requestJson<{staff:boolean}>("/desk",token,{method:"POST",body:JSON.stringify({action:"session"})});
          setStaff(data.staff);
          if(!data.staff){showBoard(false);go(0);}
          setPasscode(token);
        }catch(e){warn(e instanceof Error?e.message:"Sign-in failed.");}
        finally{lock(false);setDraft("");replacePassword("");}
      }}>
      <h2>{accounts?"Sign in to your kitchen":"Open the demo kitchen"}</h2>{accounts?<label>Email<input type="email" value={email} required onChange={e=>setEmail(e.target.value)}/></label>:<p>Order for a celebration, review bulk requests or recover from a disruption. Use fictional details in this shared demo.</p>}
      <label>{accounts?"Password":"Demo passcode"}<input type="password" required value={draft} onChange={e=>setDraft(e.target.value)} autoComplete="off"/></label>
      {accounts&&<details><summary>First sign-in with an invitation?</summary>
        <p>Enter your temporary password above and choose a new one below. Use at least 12 characters with uppercase, lowercase, a number and a symbol.</p>
        <label>New password<input type="password" minLength={12} value={replacement} onChange={e=>replacePassword(e.target.value)} autoComplete="new-password"/></label></details>}
      {error && <p role="alert">{error}</p>}<button disabled={busy} className="primary">Open kitchen</button>
    </form></div></main></div>;
  return <div className="desk">
    <header><nav>
      <div className="logo"><BakeSlotMark size={36}/>BakeSlot</div>
      <div className="tabs">{tabs.slice(0,integrated?(staff?5:2):3).map((title,i)=>{
        const Icon=icons[i];
        return <button key={title} aria-pressed={tab===i} disabled={busy} onClick={()=>go(i)}><Icon size={17}/>{title}</button>;
      })}</div>
      {guest?null:accounts?<button onClick={()=>location.reload()}>Sign out</button>:<small className="local">{integrated?(emulator?"AWS emulator":"AWS demo"):"SQLite demo"} · IST</small>}
    </nav></header>
    <main>
      {guest && tab!==4 && <NextStep tab={tab} order={current}/>}
      {tab===4 ? <Winter passcode={passcode} onUnauthorized={()=>{setPasscode('');warn('Check the demo passcode.');}}/> : tab===3 ? <>
        {error && <p role="alert">{error}</p>}
        {!connected && <p role="status">Connecting to the bakery inbox...</p>}
        <Operations passcode={passcode} orders={orders} day={day} chooseDay={chooseDay}
          inbox={id=>go(2,id)} openBoard={openBoard} refresh={()=>void request()}/>
      </> : <>
      <div className="intro"><div><small>{baker?"Kitchen operations":"Winter menu · Home bakery"}</small>
        <h1>{["Order for your celebration","Track your order","Bakery inbox"][tab]}</h1></div>
        {staff&&!guest&&<a target="_blank" rel="noreferrer" href={baker?"/":"/#bakery"}>{baker?"Open customer view":"Open bakery in another tab"} ↗</a>}
      </div>
      {integrated && staff && <div className="actions" style={{marginBottom:16}}>
        <button disabled={busy} onClick={()=>openBoard(current?.plan?.due.slice(0,10) || current?.requested.slice(0,10) || date)}>Schedule &amp; disruption recovery</button>
        {!guest && !emulator && !accounts && <button disabled={busy} onClick={()=>{setPasscode("");setOrders([]);warn("");}}>Lock demo</button>}
      </div>}
      {!connected && <p role="status">Waiting for the kitchen. <button onClick={()=>void request()}>Reconnect</button></p>}
      {error && <p role="alert">{error}</p>}
      {emulator && (tab===0||tab===2) && <Practice baker={baker}/>}
      {tab===2 && integrated && connected && <Watch orders={orders} recover={openBoard} pick={id=>{
        select(id);requestAnimationFrame(()=>document.getElementById("ticket")?.scrollIntoView({block:"start"}));
      }}/>}
      {tab===0 && integrated && <Assistant token={passcode} apply={value=>{
        choose(menu.find(item=>item.name===value.product)!);quantity(value.qty);
        const fields=form.current?.elements;
        if(fields && value.note){
          const note=fields.namedItem("note") as HTMLInputElement;
          if(!note.value)note.value=value.note;
          else if(!note.value.includes(value.note))warn("Please add the eggless request to your existing instructions.");
        }
        if(fields && value.due){
          const time=fields.namedItem("time") as HTMLSelectElement;
          if(Array.from(time.options).some(o=>o.value===value.due!.slice(11,16))){
            time.value=value.due.slice(11,16);
            (fields.namedItem("date") as HTMLInputElement).value=value.due.slice(0,10);
          }
        }
        form.current?.scrollIntoView({block:"start"});
      }}/>}
      {tab===0 ? <form ref={form} className="layout" onSubmit={e=>{
        e.preventDefault();
        const data=Object.fromEntries(new FormData(e.currentTarget));
        tabStore.setItem("pending-request",key.current);
        void request("submit",{...data,id:key.current,qty,product:product.name,due:data.date+"T"+data.time});
      }}>
        <div className="paper">
          <h2>Choose your bake</h2>
          <div className="products">{menu.map((item,i)=>
            <button key={item.name} type="button" aria-pressed={product===item}
              onClick={()=>{choose(item);quantity(item.capacity===1?1:24);}}>
              <span className={"art art"+i}>{i===2?<CakeSlice size={46}/>:<CupcakeIcon berry={i===1}/>}
              {product===item && <Check size={20}/>}</span>
              <strong>{item.name}</strong><span>{item.detail}</span><b>{money(item.price)} each</b>
            </button>)}</div>
          <div className="pair"><label>Quantity · up to {product.capacity*6}
            <input type="number" required min={1} max={product.capacity*6} value={qty||""} onChange={e=>quantity(Number(e.target.value))}/></label>
            <label>Customer or company<input name="name" defaultValue={guest?(orders.length?"Arjun Events":"Ananya Studio"):undefined} maxLength={100} required placeholder="e.g. Mira · Studio North"/></label></div>
          <div className="pair"><label>Delivery date<input name="date" type="date" required defaultValue={date}/></label>
            <label>Arrive by · IST<select name="time" defaultValue="18:00">{buildTimeOptions(9,21).filter(t=>t>="09:30").map(t=><option key={t}>{t}</option>)}</select></label></div>
          <label>Delivery address<input name="address" defaultValue={guest?"Celebration Hall, Demo Street":undefined} required maxLength={200} placeholder="Building, street and locality"/></label>
          <label>Instructions for the baker (optional)<input name="note" maxLength={200} placeholder="e.g. Pack in four boxes of six for the office party"/></label>
        </div>
        <aside className="summary"><ShoppingBag size={28}/><h2>Your request</h2>
          <div className="line"><span>{qty} × {product.name}</span><strong>{money(qty*product.price)}</strong></div>
          <div className="line"><span>Local delivery</span><span>Included</span></div>
          <div className="line total">Total <b>{money(qty*product.price)}</b></div>
          <p>{count} {count===1?"tray":"trays"} · {count*(product.capacity===1?45:30)} min of oven time · One delivery</p>
          <button className="primary" disabled={!actionable}>{busy?"Sending…":"Send to bakery"} <ArrowRight size={18}/></button>
          <p>The baker reviews capacity first. You can accept or decline a different time. No payment is taken.</p>
          <small>Demo prices · Use fictional details</small>
        </aside>
      </form> : !current ? <div className="paper"><ClipboardList/><h2>{baker?"Waiting for requests":"No orders yet"}</h2>
        <button className="primary" onClick={()=>go(0)}>Create an order</button></div> :
      <div className="layout queue">
        <aside className="paper"><small>{orders.length} requests {baker && "· "+orders.filter(o=>o.status==="Review").length+" to review"}</small>
          {orders.map(o=><button className="entry" key={o.id} disabled={busy} aria-pressed={current===o} onClick={()=>{select(o.id);warn("");}}>
            <b>{o.name}</b><span>{o.qty} × {o.product}</span><span>{when(o.plan && !["Review","Declined"].includes(o.status)?o.plan.due:o.requested)}</span><em>{o.status}</em>
          </button>)}
          {!baker && <button className="primary" disabled={busy} onClick={()=>go(0)}>Place another request</button>}
        </aside>
        <article id="ticket" className="paper" aria-live="polite">
          <small>{baker?current.name:"Order for "+current.name} · {current.status}</small>
          <h2>{current.qty} × {current.product} · {money(current.total)}</h2>
          <p>Requested for {when(current.requested)} · {current.address}</p>
          <Followup order={current} baker={baker} act={act} disabled={!actionable}/>
          {current.note && <p>“{current.note}”</p>}
          {current.status==="Unfulfillable"?<h3>Delivery disrupted. Please contact the bakery to arrange another time.</h3>:current.status==="Declined"?<h3>Request closed. No time reserved.</h3>:
          <div className="decision">
            <small>{baker?"Capacity planner":"From the kitchen"}</small>
            {!baker && review ? <h3>Received by the bakery. Waiting for review.</h3> :
              !plan?<h3>No opening on the requested day or the following day. Check another date with the customer.</h3>:
              <><h3>{review?(changed?"Offer ":"Available · "):offered?"New time offered · ":"Delivery · "}{when(plan.due)}</h3>
                {(review||offered) && <p>{plan.reason} {changed && "The time is reserved only after customer acceptance."}</p>}</>}
            {baker && review && <div className="actions">{plan && <button className="primary" disabled={!actionable} onClick={()=>act("approve")}>{changed?"Send alternative":"Confirm booking"}</button>}
              <button disabled={!actionable} onClick={()=>act("decline")}>Decline</button></div>}
            {!baker && offered && <div className="actions"><button className="primary" disabled={!actionable} onClick={()=>act("accept")}>Accept new time</button><button disabled={!actionable} onClick={()=>act("decline")}>Decline</button></div>}
            {baker && offered && <p>Waiting for customer acceptance.</p>}
            {baker && next[current.status] && <button className="primary" disabled={!actionable} onClick={()=>act("advance")}>{next[current.status]}</button>}
          </div>}
          {baker && (review||offered) && <Evidence order={current}/>}
          {baker && plan && current.status!=="Declined" && <>
            <h3>{review||offered?"Proposed":"Reserved"} production plan · {current.trays} {current.trays===1?"tray":"trays"}</h3>
            <p>One baker, one oven and one rider · {formatDateIST(plan.due)} IST</p>
            {plan.steps.map(s=><div key={s.label} className="line step"><span>{s.label}</span><small>{s.resource||"Rest"}</small><span>{s.start.slice(11,16)} – {s.end.slice(11,16)}</span></div>)}</>}
          <h3>Order history</h3>
          {current.history.map((event,i)=><p className="event" key={i}><Check size={16}/>{event}</p>)}
          {staff && !baker && review && <button className="primary" disabled={busy} onClick={()=>go(2,current.id)}>Review as baker <ArrowRight size={16}/></button>}
        </article>
      </div>}
      </>}
      {tab!==4 && <footer>{guest?"Private demo":accounts?"Account session":"Shared demo"} · Active order views refresh every {integrated?5:2.5} seconds · No automatic calls or payments</footer>}
    </main>
  </div>;
}

function CupcakeIcon({berry}:{berry:boolean}) {
  return <svg width="74" height="74" viewBox="0 0 80 80" aria-hidden="true">
    <ellipse cx="40" cy="70" rx="27" ry="4" fill="#492a221c"/>
    <path d="M17 40H63L56 68Q40 73 24 68Z" fill={berry?"#be5669":"#9b573a"}/>
    <path d="M26 45L30 65M35 45L37 67M45 45L43 67M54 45L50 65" stroke="#ffdfaf" strokeWidth="3"/>
    <path d="M17 42Q9 34 23 29Q16 22 33 19Q40 17 39 8Q58 15 54 23Q66 24 59 31Q72 38 60 43Z" fill={berry?"#f5afba":"#633526"}/>
    <path d="M24 29Q41 32 54 23M20 38Q44 41 59 31" fill="none" stroke={berry?"#ca6077":"#a16a47"} strokeWidth="3"/>
    <circle cx="43" cy="12" r="6" fill="#ba344c"/><path d="M45 8Q47 2 54 4" stroke="#286047" strokeWidth="3" fill="none"/>
  </svg>;
}
