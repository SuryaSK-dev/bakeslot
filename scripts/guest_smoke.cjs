const {chromium} = require("../frontend/node_modules/.qa/node_modules/playwright-core");
const {strict: assert} = require("node:assert");
const site = new URL(process.env.DEMO_SITE || "http://127.0.0.1:5398/");
const width = Number(process.env.DEMO_WIDTH || 390);
(async()=>{
  const browser = await chromium.launch({channel:"chrome"});
  const context = await browser.newContext({viewport:{width,height:844}, serviceWorkers:"block"});
  const forbidden = [], errors = [];
  // Fail on attempted API traffic, even if the interface appears to work.
  // Record the attempt and abort it before it can reach a live booking service.
  await context.route("**/*",route=>{
    const r = route.request(), url = new URL(r.url());
    if(url.origin!==site.origin || r.method()!=="GET" || /^\/(api|desk|winter|orders|schedule|disruptions)(\/|$)/.test(url.pathname)){
      forbidden.push(r.method()+" "+url.pathname);
      return route.abort();
    }
    return route.continue();
  });
  const page = await context.newPage();
  page.on("pageerror",e=>errors.push(e.message));
  page.on("console",m=>{if(m.type()==="error") console.warn(m.text().slice(0,180));});
  page.setDefaultTimeout(7000);
  const button=name=>page.getByRole("button",{name,exact:true}).click();
  const check=async (value,timeout=7000)=>{
    await page.getByText(value,{exact:false}).first().waitFor({timeout});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),"Mobile overflow at "+value);
    console.log("OK",value);
  };
  async function shot(label){
    if(process.env.DEMO_QA) await page.screenshot({path:process.env.DEMO_QA+"/"+label+width+".jpg",quality:82});
  }
  try{
    await page.goto(site.href);
    await check("Sign in to your kitchen");
    await shot("landing");
    await page.evaluate(()=>{
      sessionStorage.setItem("pending-request","live-key-untouched");
      sessionStorage.setItem("bakeslot-winter-session","live-session-untouched");
    });
    await page.getByRole("link",{name:"Try Demo"}).click();
    await check("Create AI draft",65000);
    await shot("order");
    await button("Create AI draft");
    await check("Check your order");
    await button("Use draft");
    await button("Send to bakery");
    await check("Received by the bakery.");
    await button("Review as baker");
    await check("Proposed production plan");
    await shot("bakery");
    await button("Confirm booking");
    await check("Start production");
    await button("Operations");
    await check("Kitchen operations");
    await button("Bakery inbox");
    await button("Schedule & disruption recovery");
    await page.getByText("Rider",{exact:true}).first().click();
    await page.getByLabel("Outage start").selectOption("17:30");
    await page.getByLabel("Outage end").selectOption("18:00");
    await button("Preview recovery plan");
    await check("Recovery impact");
    await button("Approve recovery plan");
    await check(/recovery plan applied|^approved$|successfully applied/i);
    await page.getByRole("button",{name:/Bakery inbox/}).first().click();
    await button("My orders");
    await check("Time revised");
    await button("Request a call");
    await check("Customer requested a call");
    await button("Bakery inbox");
    await check("Call requested");
    await button("Mark follow-up complete");
    await check("Follow-up completed");
    await button("Order");
    await page.locator('[name=time]').selectOption("18:30");
    await button("Send to bakery");
    await button("Review as baker");
    await check("Send alternative");
    await button("Send alternative");
    await button("My orders");
    await button("Accept new time");
    await button("Bakery inbox");
    for(const label of ["Start production","Mark packed","Dispatch order","Mark delivered"]) await button(label);
    await check("Delivered");
    await button("Winter lab");
    await check("Run comparison",20000);
    await shot("winter");
    await button("My orders");
    await check("Delivered");
    // The same browser context shares site storage. A new tab must still start empty.
    const other=await context.newPage();
    await other.goto(new URL("demo/#tracking",site).href);
    await other.getByText("No orders yet").waitFor({timeout:50000});
    await other.close();
    await button("Reset demo");
    await check("Create AI draft",50000);
    await button("My orders");
    await check("No orders yet");
    assert.deepEqual(await page.evaluate(()=>[sessionStorage.getItem("pending-request"),sessionStorage.getItem("bakeslot-winter-session")]),["live-key-untouched","live-session-untouched"]);
    await page.getByRole("link",{name:"Exit demo"}).click();
    await check("Sign in to your kitchen");
    assert.deepEqual(errors,[]);
    assert.deepEqual(forbidden,[]);
    console.log("PASS: no API calls, isolated sessions, reset, exit, live storage intact");
  }catch(e){
    console.error(e.message.slice(0,480),errors.slice(0,3),forbidden);
    console.error((await page.locator("body").innerText()).slice(0,1250));
    await shot("failure");
    process.exitCode=1;
  }finally{await browser.close();}
})();