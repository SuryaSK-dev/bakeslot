const {chromium}=require('../frontend/node_modules/.qa/node_modules/playwright-core');
(async()=>{
 const browser=await chromium.launch({channel:"chrome"});
 const page=await browser.newPage({viewport:{width:390,height:844}});
 const origin="http://127.0.0.1:5310/";
 page.setDefaultTimeout(6500);
 const click=name=>page.getByRole('button',{name,exact:true}).click();
 const check=async text=>{await page.getByText(text,{exact:false}).first().waitFor(); if(await page.evaluate(()=>document.documentElement.scrollWidth>390)) throw Error('Mobile overflow'); console.log(text)};
 try{
 await page.goto(origin);
 await page.getByText("Start with a customer message").click();
 await click("Try office party");await click("Read with rules");
 await click("Use draft");
 await page.locator('[name=name]').fill("Ananya");
 await page.locator('[name=address]').fill("Office hall");
 console.log(await page.locator('[name=date]').inputValue(),await page.locator('[name=time]').inputValue());
 await click("Send to bakery");await check('Review as baker');
 await click("Review as baker");await click("Confirm booking");await check("Start production");
 await click("Schedule & disruption recovery");
 await page.getByText("Rider",{exact:true}).first().click();
 await page.getByLabel("Outage start").selectOption("17:30");
 await page.getByLabel("Outage end").selectOption("18:00");
 await click("Preview recovery plan");await click("Approve recovery plan");
 await page.getByText(/recovery plan applied|^approved$|successfully applied/i).first().waitFor();
 await page.goto(origin+'#tracking');await page.reload();await check("Request a call");
 await click("Request a call");await check("Customer requested a call");
 await click("Bakery inbox");await check("Call requested");
 await click("Mark follow-up complete");await check("Follow-up completed");
 }catch(e){console.error(e.message.slice(0,250));process.exitCode=1}
 finally{await browser.close()}
})();
