// A small TF-IDF nearest-neighbour classifier. Only these labelled phrases
// participate in fitting. Customer messages are never added to the corpus.
export const menu = [
  {name:"Cocoa cupcakes", price:95, capacity:12, detail:"Dark chocolate ganache"},
  {name:"Berry cupcakes", price:110, capacity:12, detail:"Strawberry buttercream"},
  {name:"Chocolate cake", price:950, capacity:1, detail:"1 kg · Chocolate truffle"},
];
export const products = menu.map(item=>item.name);
const corpus = [
  ["cocoa cupcakes", "chocolate cupcake", "choco cupcakes", "cacao cupcake", "dark chocolate cupcakes", "ganache cupcakes"],
  ["berry cupcakes", "strawberry cupcake", "berry buttercream cupcakes", "strawberry cupcakes", "berry cup cakes"],
  ["chocolate cake", "choco cake", "chocolate truffle", "truffle cake", "dark chocolate cake", "cocoa cake"],
  ["cupcakes", "cupcake", "cake", "cakes", "chocolate", "cocoa", "berry", "vanilla cupcakes", "vanilla cake", "berry cake", "red velvet cake", "cheesecake", "cookies", "brownies"]
];

function features(text:string) {
  const grams = new Set<string>();
  for(const word of text.toLowerCase().match(/[a-z]+/g) || []){
    const token = "^"+word.replace(/s$/,"")+"$";
    for(const size of [3,4]) for(let i=0;i+size<=token.length;i++) grams.add(token.slice(i,i+size));
  }
  return grams;
}
const rows = corpus.flatMap((group,label)=>group.map(phrase=>({label,grams:features(phrase)})));
const frequency = new Map<string,number>();
for(const {grams} of rows) for(const gram of grams) frequency.set(gram,(frequency.get(gram)||0)+1);
function weight(gram:string){
  return (1+Math.log((rows.length+1)/(1+frequency.get(gram)!)))**2;
}

function classify(text:string) {
  const grams = [...features(text)].filter(g=>frequency.has(g));
  const size = grams.reduce((sum,g)=>sum+weight(g),0);
  if(!size)return "";
  const scores=corpus.map(()=>0);
  for(const row of rows){
    const dot=grams.reduce((sum,g)=>sum+(row.grams.has(g)?weight(g):0),0);
    const norm=[...row.grams].reduce((sum,g)=>sum+weight(g),0);
    scores[row.label]=Math.max(scores[row.label],dot/Math.sqrt(size*norm));
  }
  const [first,second]=scores.map((score,label)=>({score,label})).sort((a,b)=>b.score-a.score);
  if(first.score<0.64 || first.score-second.score<0.06)return "";
  return products[first.label] || "";
}

const numbers: Record<string,number> = {one:1,two:2,three:3,four:4,five:5,six:6,seven:7,eight:8,nine:9,ten:10,eleven:11,twelve:12,ek:1,do:2,teen:3,char:4,paanch:5,chhe:6};
const months=["jan","feb","mar","apr","may","jun","jul","aug","sep","oct","nov","dec"];
const pad=(n:number)=>String(n).padStart(2,"0");
export function istNow(now=new Date()){
  return new Date(now.getTime()+330*60000).toISOString().slice(0,16);
}
export function readMessage(input:string,now=new Date()){
  let text=input.normalize("NFKC").toLowerCase().replace(/\bcup[\s-]+cake/g,"cupcake")
    .replace(/\b(?:half a dozen|half dozen)\b/g,"6")
    .replace(/\b(?:one|two|three|four|five|six|ek|do|teen|char|\d+)\s+(?:dozen|darjan)\b/g,s=>{
      const n=s.split(/\s+/)[0];return String((numbers[n]||Number(n))*12);
    }).replace(/\b(?:a dozen|dozen|darjan)\b/g,"12");
  if(/\b(?:cancel|instead|except|not|don't|dont|either|or|nahi|nahin|mixed|assorted)\b/.test(text))
    throw Error("Please give one clear request without alternatives or cancellations.");
  const today=istNow(now).slice(0,10);
  const days:string[]=[];
  text=text.replace(/\b(?:day after tomorrow|tomorrow|tmrw|kal|parso|today|aaj|christmas eve|christmas day|\d{4}-\d\d-\d\d|\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*(?:\s+(?:20\d\d))?)\b/g,s=>{
    if(/^\d{4}-/.test(s))days.push(s);
    else if(/^\d|^christmas/.test(s)){
      const parts=s.match(/^(\d+)\w*\s+([a-z]+)(?:\s+(\d{4}))?/);
      const md=parts?pad(months.indexOf(parts[2].slice(0,3))+1)+"-"+pad(+parts[1]):s==="christmas eve"?"12-24":"12-25";
      days.push((parts?.[3]||(+today.slice(0,4)+Number(md<today.slice(5))))+"-"+md);
    }else{
      const offset=/parso|day after/.test(s)?2:/today|aaj/.test(s)?0:1;
      days.push(new Date(Date.parse(today)+offset*86400000).toISOString().slice(0,10));
    }
    return " ";
  });
  const times:string[]=[];
  const evening=/\b(shaam|sham|evening|raat)\b/.test(text);
  text=text.replace(/\b(\d{1,2})(?::(\d\d))?\s*(am|pm|baje|bajey|ko|(?<=\d:\d\d))\b/g,(_,h,m,suffix)=>{
    let hour=Number(h);
    if(/^(am|pm)$/.test(suffix)&&(!hour||hour>12))throw Error("Check the time and specify AM or PM.");
    if(suffix==="pm" || (evening&&suffix!=="am"&&hour<12))hour=hour%12+12;
    else if(suffix==="am"&&hour===12)hour=0;
    times.push(pad(hour)+":"+(m||"00"));return " @ ";
  });
  if(days.length>1||times.length>1)throw Error("Use one delivery date and one time per request.");
  const day=days[0]||"";
  if(day&&(!Number.isFinite(Date.parse(day))||new Date(day).toISOString().slice(0,10)!==day))throw Error("Check the calendar date.");
  text=text.replace(/\b1\s*kg\b/g," ").replace(/\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|ek|do|teen|char|paanch|chhe)\b/g,w=>String(numbers[w]));
  if(/\b(?:at|by|shaam|sham|evening)\s+\d{1,2}\b/.test(text))
    throw Error("Please add AM or PM to the delivery time, for example 6 pm.");
  const quantities=text.match(/\b\d+\b/g)||[];
  if(quantities.length>1||(/\b(?:berry|strawberry)\b/.test(text)&&/\b(?:cocoa|choco|chocolate|truffle)\b/.test(text))||
      (/\bcupcakes?\b/.test(text)&&/\bcakes?\b/.test(text)))
    throw Error("I found more than one quantity or product. Send one item at a time and put packing details in the instructions.");
  if(/\d\s*(?:kg|grams?|g)\b|-\d|\d[.,]\d/.test(text))throw Error("Use a whole piece count. Chocolate cakes are 1 kg each.");
  if(/\b(?:vanilla|cookies?|brownies?|muffins?|cheesecake|pistachio|red velvet)\b/.test(text))
    return {product:"",qty:quantities[0]||"",day,time:times[0]||"",note:""};
  const product=classify(text);
  const qty=quantities[0]||"";
  const note=/\b(?:eggless|without eggs?|no eggs?)\b/.test(text)?"Eggless requested. Confirm with the baker.":"";
  return {product,qty,day,time:times[0]||"",note};
}

export type Suggestion=ReturnType<typeof readMessage>;
export function validateDraft(d:Suggestion,now=new Date()){
  if(!products.some(p=>p===d.product))return "Which menu item did you mean?";
  const max=menu[products.indexOf(d.product)].capacity*6;
  if(!/^\d+$/.test(d.qty)||+d.qty<1||+d.qty>max)return "Enter 1 to "+max+" pieces for this product.";
  if(!d.day||!d.time)return "Choose the missing date or time in IST.";
  if(!/^(?:\d\d):(?:00|15|30|45)$/.test(d.time)||d.time<"09:30"||d.time>"21:00")return "Choose a 15-minute slot between 09:30 and 21:00 IST.";
  const due=Date.parse(d.day+"T"+d.time+":00+05:30");
  if(!Number.isFinite(due)||due<=now.getTime()||due-now.getTime()>366*86400000)return "Choose a future delivery within one year.";
  return "";
}
