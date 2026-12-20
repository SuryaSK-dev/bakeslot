import {useEffect,useState} from "react";
import {Activity} from "lucide-react";
type Report={practice:string; checked?:string;alerts?:string[];watch?:{open:number}};
export function Practice({baker}:{baker:boolean}){
  const [report,set]=useState<Report>();
  useEffect(()=>{
    let active=true;
    async function load(){
      try{
        const response=await fetch("/api/review",{cache:"no-store"});
        if(active&&response.ok)set(await response.json());
      }catch{if(active)set(undefined);}
    }
    void load();
    const timer=setInterval(load,15000);
    return ()=>{active=false;clearInterval(timer);};
  },[]);
  if(!report?.alerts)return null;
  return <details className="assistant" open={!baker}>
    <summary><Activity size={18}/>{baker?"Local alert log · "+(report.watch?.open??0)+" open":"Christmas rush · Try the office order"}</summary>
    {baker?<><p>Last sweep {report.checked||"pending"} IST · every 15 seconds · no messages sent</p>
      {report.alerts.length ? report.alerts.map((a,i)=><p key={i}>{a}</p>):<p>No alerts recorded yet.</p>}</>:
    <><p>Meera has one rider. Ananya needs 24 cocoa cupcakes for a party. Try the message below, use the draft and send it with fictional details.</p>
    <p>Choose tomorrow for a fresh booking or {report.practice} at 18:00 to compete with a reserved trip. Review as baker, then check My orders.</p></>}
  </details>
}
