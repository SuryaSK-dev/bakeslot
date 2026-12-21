import {useEffect, useState, type ReactNode} from "react";
import {ArrowRight,ChefHat,Play,RotateCcw,ShieldCheck,Snowflake} from "lucide-react";
import {BakeSlotMark} from "./components/BakeSlotMark";
import type {Order} from "./Desk";
import "./guest.css";

export function DemoInvite(){
  return <section className="demo-invite">
    <div className="guest-tag"><Snowflake size={17}/> Christmas Eve rush</div>
    <h1>Can you promise<br/>a 6 PM delivery?</h1>
    <p>Take a party order for 24 cupcakes. Switch to the bakery, check the oven and rescue the delivery when your rider is unavailable.</p>
    <a href="/demo/" className="try-demo"><Play size={17} fill="currentColor"/>Try Demo<ArrowRight size={18}/></a>
    <span className="guest-safety"><ShieldCheck size={17}/>No account needed. Orders stay in this tab.</span>
    <a className="watch-demo" href="https://youtu.be/zgSyRSGmpQk" target="_blank" rel="noreferrer">Watch the 2:43 walkthrough ↗</a>
  </section>;
}

export function PracticeKitchen({children}:{children:ReactNode}){
  const [status,set]=useState("loading");
  useEffect(()=>{
    document.title="BakeSlot · Practice kitchen";
    import("./guestClient").then(client=>client.startDemo()).then(()=>set("ready"),()=>set("error"));
  },[]);
  return <>
    <div className="guest-bar">
      <span><ChefHat size={18}/>Demo kitchen <span>· This tab only · No alerts sent</span></span>
      <div><button onClick={()=>location.replace("/demo/")}><RotateCcw size={15}/> Reset demo</button>
        <a href="/" onClick={e=>{e.preventDefault();location.replace("/")}}>Exit demo</a></div>
    </div>
    {status==="ready"?children:<main className="guest-loading">
      <div className="logo"><BakeSlotMark/> BakeSlot</div>
      {status==="error"?<div role="alert"><h2>The demo couldn’t load.</h2><p>Check your connection and select Reset demo.</p></div>:
        <div role="status"><h2>Preparing your practice kitchen…</h2>
        <progress aria-label="Loading local scheduler"/><p>Loading the scheduler in your browser. Your first visit may take a few seconds.</p></div>}
      <a href="https://youtu.be/zgSyRSGmpQk" target="_blank" rel="noreferrer">Watch the walkthrough ↗</a>
    </main>}
  </>;
}

export function NextStep({tab,order}:{tab:number;order?:Order}){
  const baker=tab===2;
  let tip="Choose Create AI draft, then Use draft. We’ve filled in fictional delivery details. Select Send to bakery to continue.";
  if (tab===3) tip="Select your booking date to see the workload. Visit Bakery inbox to simulate a rider outage.";
  else if(tab!==0){
    if (!order) tip="Start in Order to send your first request, then review it in Bakery inbox.";
    else if(order.status==="Review") tip=baker?"Check the trays and delivery slot. Confirm the booking, or send the proposed alternative if the rider is busy.":"Choose Review as baker below to open the request in Bakery inbox.";
    else if(order.status==="Time offered") tip="Go to My orders and accept the new time to reserve it.";
    else if(order.followup==="pending") tip="Check the revised delivery in My orders. Request a call or acknowledge the change.";
    else if(order.followup==="call") tip="Open Bakery inbox, select the callback and mark follow-up complete. No calls or emails are sent.";
    else if(order.status==="Confirmed" && !order.followup) tip="Try a second order at the same time, or open Schedule & disruption recovery. Block the rider’s trip (17:30–18:00 for 6 PM) and preview the changes.";
    else if(order.status==="Delivered") tip="Delivery complete. Try a new order or compare 50 requests in Winter lab.";
    else if(["Declined","Unfulfillable"].includes(order.status)) tip="Start a new request in Order and try another delivery time.";
    else tip="Use Bakery inbox to move the order through production, packing, dispatch and delivery.";
  }
  return <div className="guest-tip"><strong>{tab===0?"Ananya’s office party · 24 cupcakes":baker?"Baker’s turn":"Next step"}</strong><span>{tip}</span></div>;
}
