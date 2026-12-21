# Try Demo

[Open the practice kitchen](https://bakeslot.amplify.app/demo/) or select **Try Demo** from the sign-in page. Use fictional details. There is no guest account or shared password.

1. Select **Create AI draft** on the prefilled office order. Review 24 cocoa cupcakes for tomorrow at 18:00 IST. Choose **Use draft** and **Send to bakery**.
2. In **My orders**, choose **Review as baker**, inspect the two trays and select **Confirm booking**. Use **Operations** to see the kitchen workload.
3. From **Bakery inbox**, select the confirmed order and **Schedule & disruption recovery**. Choose **Rider** and set the outage to 17:30–18:00. Select **Preview recovery plan**. Check which delivery moves, then **Approve recovery plan**.
4. Return to **Bakery inbox** and switch to **My orders**. Choose **Request a call**. In **Bakery inbox**, select the ticket and **Mark follow-up complete**. This is a simulated callback. The demo sends no alerts and places no calls.
5. Try another order at the revised time. Select **Send alternative** as the baker, then **Accept new time** in **My orders**. Advance the ticket through production, packing, dispatch and delivery in **Bakery inbox**.
6. In **Winter lab**, choose **Import kitchen bookings**, set **Kitchen date** to your order’s delivery date and select **Run comparison**. Only this tab’s active practice bookings are available. Select **Reset demo** to start again. **Exit demo** returns to the sign-in page.

## Isolation and limits

The guest page is a separate Vite build under `/demo/`. The hosted site's Cognito settings and booking API URL are excluded from this build. The guest client passes JSON to one browser worker. No user input is evaluated as Python. The worker loads static files from the same site and keeps a private kitchen in memory. Each new tab or reload starts fresh, including Winter Lab. Importing bookings uses this tab's practice orders only.

The worker uses the Python scheduling, batch planning, recovery, parser and Winter Lab code from this repository. The in-memory request handler simulates staff and customer actions. It does not exercise DynamoDB transactions, user identity, email delivery or background AWS monitoring. Only the signed-in site connects to the real booking service. Public access to this browser simulation grants no access to the live API.

The browser runtime is [Pyodide 0.27.7](https://github.com/pyodide/pyodide/tree/0.27.7), distributed under [MPL 2.0](https://www.mozilla.org/en-US/MPL/2.0/). It loads on entering the demo, so the first visit needs a connection and a browser with WebAssembly support.

## Reproduce the isolation check

From the repository root, use Node 22.18+ and Chrome. The two dummy build settings below enable the sign-in screen for this local test only. Run in a fresh PowerShell session. Do not deploy a build made with the test settings.

```powershell
npm.cmd ci --prefix frontend
npm.cmd install --prefix frontend/node_modules/.qa --no-save playwright-core@1.66.1
$env:VITE_COGNITO_CLIENT = "local-ui-test"
$env:VITE_COGNITO_REGION = "ap-south-1"
$env:VITE_API_URL = "https://example.invalid"
npm.cmd run build --prefix frontend
python -m http.server 5398 --bind 127.0.0.1 --directory frontend/dist
```

In a second terminal run `node scripts/guest_smoke.cjs`. The browser blocks non-GET requests and external origins. The test checks the customer and bakery flow, a second tab, reset, exit and preservation of the signed-in app's storage keys. Set `DEMO_WIDTH` to change the viewport from 390 pixels. Set `DEMO_SITE` to the Amplify site root to check a hosted release.
