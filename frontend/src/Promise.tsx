import {readMessage,validateDraft,products,menu,type Suggestion} from "./orderModel";
import {buildTimeOptions} from "./utils";
import {useState} from "react";
import {BellRing, CircleCheck, Clock3, MessageSquareText, ArrowUpRight, ShieldCheck} from "lucide-react";
import {requestJson} from "./api";
import type {Order} from "./Desk";
import "./promise.css";

export const accounts = import.meta.env.MODE !== "emulator" && !!import.meta.env.VITE_COGNITO_CLIENT;
export async function login(email:string,password:string,newPassword:string) {
  const region=import.meta.env.VITE_COGNITO_REGION;
  if(!region) throw Error("Account region is missing.");
  const response=await fetch("https://cognito-idp."+region+".amazonaws.com/",{
    method:"POST",headers:{"Content-Type":"application/x-amz-json-1.1","X-Amz-Target":"AWSCognitoIdentityProviderService.InitiateAuth"},
    body:JSON.stringify({AuthFlow:"USER_PASSWORD_AUTH",ClientId:import.meta.env.VITE_COGNITO_CLIENT,
      AuthParameters:{USERNAME:email.trim(),PASSWORD:password}})
  });
  let result=await response.json();
  if(result.ChallengeName==="NEW_PASSWORD_REQUIRED"){
    if(!newPassword) throw Error("Enter a new password below to complete your invitation.");
    const change=await fetch("https://cognito-idp."+region+".amazonaws.com/",{
      method:"POST",headers:{"Content-Type":"application/x-amz-json-1.1","X-Amz-Target":"AWSCognitoIdentityProviderService.RespondToAuthChallenge"},
      body:JSON.stringify({ClientId:import.meta.env.VITE_COGNITO_CLIENT,ChallengeName:result.ChallengeName,
        Session:result.Session,ChallengeResponses:{USERNAME:result.ChallengeParameters?.USER_ID_FOR_SRP || email.trim(),NEW_PASSWORD:newPassword}})
    });
    result=await change.json();
    if(!result.AuthenticationResult?.AccessToken) throw Error("Could not set the new password. Check the invitation and password requirements.");
  }
  if(!result.AuthenticationResult?.AccessToken) throw Error("Check your email and password or request a new invitation.");
  return result.AuthenticationResult.AccessToken as string;
}

export function Watch({orders,pick,recover}:{orders:Order[];pick:(id:string)=>void;recover:(day:string)=>void}){
  const alerts=orders.filter(o=>o.attention);
  const open=orders.filter(o=>!["Delivered","Declined","Unfulfillable"].includes(o.status));
  const first=alerts[0] || open[0];
  return <section className="watch">
    <div className="watch-title"><div><small><BellRing size={15}/> Kitchen watch · IST</small>
      <h2>{alerts.length ? alerts.length+" need attention":"All caught up"}</h2>
      <p>Based on recorded milestones and customer replies. Confirm progress with your team.</p></div>
      <div className="watch-numbers"><span><b>{open.length}</b>Active</span><span><b>{orders.filter(o=>o.status==="Review").length}</b>For review</span>
      <span><b>{orders.filter(o=>o.followup==="call"&&o.status!=="Delivered").length}</b>Callbacks</span></div></div>
    {alerts.map(o=><button className="exception" key={o.id} onClick={()=>pick(o.id)}>
      <Clock3 size={19}/><span><strong>{o.name} · {o.attention?.[0]}</strong>{o.attention?.[1]}</span><ArrowUpRight size={18}/></button>)}
    {first&&<button className="plan-link" onClick={()=>recover((first.plan?.due||first.requested).slice(0,10))}>Review schedule &amp; outages · {(first.plan?.due||first.requested).slice(0,10)} <ArrowUpRight size={16}/></button>}
  </section>
}

export function Followup({order,baker,act,disabled}:{order:Order;baker:boolean;act:(s:string)=>void;disabled:boolean}){
  const state=order.followup;
  if(!state || order.status==="Delivered")return null;
  return <section className="response" aria-live="polite">
    <small><CircleCheck size={16}/> Delivery update</small>
    <h3>{state==="pending"?"Time revised · "+order.plan?.due.slice(0,16).replace("T"," · ")+" IST":
        state==="call"?"Customer requested a call":state==="resolved"?"Follow-up completed":"New time acknowledged"}</h3>
    {state==="pending"&&(baker?<p>Waiting for a reply in My orders.</p>:<>
      <p>Your booking has changed. Acknowledging confirms you saw this update. Asking for help keeps your slot.</p>
      <div className="actions"><button className="primary" disabled={disabled} onClick={()=>act("ack")}>I’ve seen the change</button>
      <button disabled={disabled} onClick={()=>act("call")}>Request a call</button></div></>)}
    {state==="call"&&<><p>Use your existing contact channel. BakeSlot does not place calls.</p>
      {baker&&<button disabled={disabled} onClick={()=>act("resolve")}>Mark follow-up complete</button>}</>}
  </section>
}

type Draft={note?:string;product:string;qty:number;due:string|null;engine:string};
export function Assistant({token,apply}:{token:string;apply:(value:Draft)=>void}){
  const [text,set]=useState(import.meta.env.MODE==="guest"?"24 cocoa cupcakes tomorrow at 6 pm":"");
  const [suggestion,suggest]=useState<Suggestion>();
  const [result,show]=useState<Draft>();
  const [error,warn]=useState("");
  const [busy,wait]=useState(false);
  function predict(){
    warn("");show(undefined);suggest(undefined);
    try{suggest(readMessage(text));}catch(e){warn(e instanceof Error?e.message:"Please rephrase the order.");}
  }
  async function extract(ai=false){
    suggest(undefined);
    wait(true);warn("");show(undefined);
    try {
      const response=await requestJson<Draft>("/desk",token,{method:"POST",body:JSON.stringify({action:"draft",text,ai})});
      show(response.data);
    }catch(e){warn(e instanceof Error?e.message:"Could not read the request.");}
    finally{wait(false);}
  }
  return <details className="assistant" open><summary><MessageSquareText size={19}/> Start with a customer message <small>On-device AI</small></summary>
    <p>Describe one bake in English or Hinglish. AI matches the menu on this device. Check any special instructions before sending.</p>
    <textarea aria-label="Customer message" value={text} maxLength={500} disabled={busy}
      onChange={e=>{set(e.target.value);show(undefined);suggest(undefined);warn("");}} placeholder="24 cocoa cupcakes tomorrow at 6 pm"/>
    <div className="actions">
      <button className="primary" type="button" disabled={!text.trim()||busy} onClick={predict}>Create AI draft</button>
      <button type="button" disabled={busy} onClick={()=>{set("24 cocoa cupcakes tomorrow at 6 pm");show(undefined);suggest(undefined);warn("");}}>Try office party</button>
      <button type="button" disabled={busy} onClick={()=>{set("Kal shaam 6 baje do dozen strawberry cupcakes chahiye");show(undefined);suggest(undefined);warn("");}}>Try Hinglish</button>
      <button type="button" disabled={!text.trim()||busy} onClick={()=>extract()}>Read with rules</button>
      {import.meta.env.MODE!=="emulator"&&import.meta.env.VITE_BEDROCK==="true"&&<button type="button" disabled={!text.trim()||busy} onClick={()=>extract(true)}>Send to Bedrock</button>}</div>
    {error&&<p role="alert">{error}</p>}
    <p className="draft-hint">AI drafts stay in this browser. {import.meta.env.MODE==="guest"?"Rules also run locally.":"“Read with rules” sends text to BakeSlot."} Only the order form submits a request.</p>
    {suggestion&&<Preview initial={suggestion} key={text} apply={apply}/>}
    {busy&&<p role="status">Reading request…</p>}
    {result&&<div className="response"><small><ShieldCheck size={16}/> {result.engine} · Preview only</small>
      <h3>{result.qty} × {result.product}</h3><p>{result.due?"Detected "+result.due.slice(0,16).replace("T"," · ")+" IST. ":""}Check date and time below before sending.</p>
      <button type="button" className="primary" onClick={()=>apply(result)}>Use draft</button></div>}
  </details>
}

function Preview({initial,apply}:{initial:Suggestion;apply:(draft:Draft)=>void}){
  const [d,change]=useState(initial);
  const issue=validateDraft(d);
  const update=(name:keyof Suggestion,value:string)=>change({...d,[name]:value});
  const item=products.indexOf(d.product);
  return <section className="response">
    <small><ShieldCheck size={16}/> On-device AI · Review before applying</small>
    <h3>{!initial.product?"Which bake did you mean?":"Check your order"}</h3>
    <div className="pair">
      <label>Suggested product<select value={d.product} onChange={e=>update("product",e.target.value)}>
        <option value="">Select a bake</option>{products.map(p=><option key={p}>{p}</option>)}
      </select></label>
      <label>Pieces<input type="number" min={1} value={d.qty} onChange={e=>update("qty",e.target.value)}/></label>
      <label>Delivery day<input type="date" value={d.day} onChange={e=>update("day",e.target.value)}/></label>
      <label>Delivery time · IST<select value={d.time} onChange={e=>update("time",e.target.value)}>
        <option value="">Choose a time</option>
        {buildTimeOptions(9,21).filter(t=>t>="09:30").map(t=><option key={t}>{t}</option>)}
      </select></label>
    </div>
    {d.note&&<p>{d.note}</p>}
    <p role="status">{issue||(`₹${(menu[item].price*Number(d.qty)).toLocaleString("en-IN")} · ${Math.ceil(+d.qty/menu[item].capacity)} tray(s) · Bakery approval required`)}</p>
    <button type="button" className="primary" disabled={!!issue} onClick={()=>{
      if(!validateDraft(d))apply({product:d.product,qty:+d.qty,due:d.day+"T"+d.time,engine:"Local AI",note:d.note});
    }}>Use draft</button>
  </section>
}
