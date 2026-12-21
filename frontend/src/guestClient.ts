type Response = {status:number;data:Record<string,unknown>};
type Waiter = {resolve:(response:Response)=>void; reject:(error:Error)=>void};
const pending = new Map<number,Waiter>();
let nextId = 0;
let worker: Worker | undefined;
let loading:Promise<void> | undefined;

export function startDemo(){
  // Share startup across concurrent views. A second worker would create a
  // separate kitchen, so the baker could miss the customer's order.
  if (!loading) loading = new Promise<void>((resolve,reject)=>{
    worker = new Worker("/demo/worker.js");
    const timer = window.setTimeout(fail,60000);
    function fail(){
      clearTimeout(timer);
      worker?.terminate();
      worker=undefined;
      const message=new Error("The practice kitchen could not load. Reload the demo or watch the video.");
      reject(message);
      pending.forEach(waiter=>waiter.reject(message));
      pending.clear();
    }
    worker.onerror = fail;
    worker.onmessage = ({data})=>{
      if(data.ready===false) return fail();
      if(data.ready===true){clearTimeout(timer);resolve();return;}
      pending.get(data.id)?.resolve(data);
      pending.delete(data.id);
    };
  });
  return loading;
}
export async function practiceRequest(path:string,body:BodyInit|null|undefined) {
  await startDemo();
  return new Promise<Response>((resolve,reject)=>{
    if(!worker) return reject(new Error("Reload the demo to start again."));
    const id=++nextId;
    pending.set(id,{resolve,reject});
    worker.postMessage({id,path,body:body||"{}"});
  });
}
