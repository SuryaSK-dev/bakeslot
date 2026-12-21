# BakeSlot

**Can a bakery promise 6 PM on Christmas Eve?** Two orders can fit in the oven and still compete for the same rider. BakeSlot works backwards from delivery, checks each kitchen step and helps the baker propose a time the customer can accept.

**Winter Hacks 2026 · WeMakeDevs × AWS** &nbsp; | &nbsp; [@SuryaSK-dev](https://github.com/SuryaSK-dev)

[**Watch the demo on YouTube (2:43)**](https://youtu.be/zgSyRSGmpQk) · [Open BakeSlot on AWS Amplify](https://bakeslot.amplify.app/) · [Run the demo locally](docs/promise-operations.md#rehearse-locally)

## First visit to BakeSlot

**No invitation?** [Try Demo](https://bakeslot.amplify.app/demo/) in a separate practice kitchen. Use **Create AI draft** → **Use draft** → **Send to bakery** → **Review as baker**. [Follow the full demo](docs/try-demo.md) to simulate an outage, resolve a callback and test Winter Lab. Demo data stays in this tab and clears on reload or reset. No emails are sent.

### Sign in to the live kitchen on AWS Amplify

The steps below use real reservations and require an invitation from the bakery administrator. For a practice run, use **Try Demo** instead.

1. Open [BakeSlot](https://bakeslot.amplify.app/). Enter the email address that received the invitation. Put the temporary password from that email in **Password**.
2. Expand **First sign-in with an invitation?** and enter a **New password** with at least 12 characters, including uppercase and lowercase letters, a number and a symbol.
3. Select **Open kitchen**. On later visits, use your email and new password with the invitation section closed.

Customers see **Order** and **My orders**. Staff also see [Bakery inbox](https://bakeslot.amplify.app/#bakery), [Operations](https://bakeslot.amplify.app/#operations) and [Winter lab](https://bakeslot.amplify.app/#winter). Use the tabs in the app to stay signed in. One staff account can demonstrate both roles.

### Try an office party order for 6 PM

Ananya needs 24 cupcakes for her team. The bakery has one baker, one oven and one rider. Can it deliver on time if the rider becomes unavailable?

> **The hosted kitchen saves orders and can email staff.** Use fictional details and an agreed test date with no other bookings. To explore without changing bookings, stop at the draft, use [Winter Lab](#try-the-christmas-eve-rush) as staff, or run the local demo.

1. **Customer — draft the order.** In **Order**, select **Try office party** → **Create AI draft**. Check for 24 cocoa cupcakes at 18:00 IST. Choose your future test date, then select **Use draft**. Nothing has been sent yet.
2. **Customer — send it.** Enter `Ananya Demo` and `Office Hall, Demo Street` as the customer and delivery address. Select **Send to bakery**. In **My orders**, look for *Received by the bakery. Waiting for review.* A request does not reserve a slot.
3. **Baker — check capacity.** In **Bakery inbox**, select Ananya’s request. If you placed it with a staff account, you can also choose **Review as baker** from **My orders**. Check the two trays and the rider’s trip. Select **Confirm booking** if 18:00 fits. If the kitchen proposes another time, choose **Send alternative**. The customer can then select **Accept new time** in **My orders**.
4. **Baker — preview an outage.** In **Operations**, select the delivery date to see the workload. Return to **Bakery inbox**, select the confirmed order and open **Schedule & disruption recovery**. For an 18:00 delivery, choose **Rider** and set the outage to **17:30–18:00**. For a different delivery time, use the trip shown in the reserved plan. Select **Preview recovery plan** and compare the original and proposed times.
5. **Baker — review before applying.** The preview leaves bookings unchanged. Only select **Approve recovery plan** if the change affects just your test order and you intend to reschedule it.
6. **Customer — respond to a revised time.** Return to **Bakery inbox** from the schedule. In the customer’s **My orders**, select **I’ve seen the change** or **Request a call**. A callback request appears in **Bakery inbox**. BakeSlot does not place a call. After following up, staff can select **Mark follow-up complete**.

**Optional challenge after step 3.** Request another dozen cupcakes for the same date and time before simulating the outage. Check the rider conflict in **Bakery inbox** and see which alternative the kitchen offers. [Follow the full booking walkthrough](WORKFLOW.md).

## Try the Christmas Eve rush

1. Open **Winter lab** → **Rush simulator**. Set **Workload** to **Generated requests**. Choose 50 requests, seed 24, three bakers, two ovens and three riders. Select **Run comparison**.
2. Compare **Tray sharing** with **Arrival order** and **Deadline first**. Check how many requests get their original time and how many have no slot.
3. Open **Kitchen twin**. Play the clock, select an oven and choose **Simulate outage**.
4. In **Recovery**, try **Dense fog**. Compare plans by promises kept, orders served and delay. Review who needs a call before approving a plan.
5. Open **Deliveries** and inspect an order’s revised timeline. Approval here changes only the simulation.

### One reproducible result

For the generated workload above on 24 December 2026, tray sharing scheduled **five more requests** than arrival order and met **eight more requested times**. It also increased total delay across scheduled orders by 270 minutes. A baker choosing a plan can see that trade-off.

| Strategy | Scheduled | At requested time | Later | Unscheduled | Total delay (min) | Oven use (min) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Arrival order | 41 | 23 | 18 | 9 | 1,530 | 1,380 |
| Deadline first | 37 | 12 | 25 | 13 | 1,140 | 1,275 |
| Tray sharing | 46 | 31 | 15 | 4 | 1,800 | 1,185 |

Oven use sums busy minutes across both ovens. Unscheduled requests contribute no delay minutes. These figures describe one simulation. [Reproduce the comparison offline](docs/winter-lab.md).

## Architecture

```mermaid
flowchart LR
    A[AWS Amplify] -->|Static files| B[React and TypeScript]
    B -->|HTTPS| G[API Gateway]
    G -->|/desk and /winter| W[Workflow Lambda]
    G --> O[Orders Lambda]
    G --> S[Schedule Lambda]
    G --> R[Recovery Lambda]
    G --> P[Parser Lambda]
    W -->|Requests and reservations| D[(DynamoDB)]
    W -->|Versioned WINTER sessions| D
    O -->|Conditional writes| D
    S -->|Day and slot queries| D
    R -->|Guarded approval| D
```

- **Order intake** · **Create AI draft** matches menu items in the browser with a [TF-IDF classifier](frontend/src/orderModel.ts). Parsing rules extract quantity and delivery details. The separate [rules parser](backend/bakeslot/parser.py) supports English and Hinglish. Bedrock remains disabled.
- **Kitchen Watch** · [Scheduled monitoring](docs/promise-operations.md) rechecks unresolved issues before notifying bakery staff.
- **Scheduling** · The [scheduler](backend/bakeslot/scheduler.py) works in 15-minute intervals. Cooling takes time without tying up the oven. See the [Christmas Eve timeline](ARCHITECTURE.md).
- **Reservations** · The [direct booking path](backend/bakeslot/reservations.py) writes the order, retry key and slot claims in one conditional transaction.
- **Recovery** · The [recovery handler](backend/bakeslot/recovery_handler.py) checks for changes before applying a plan. A stale proposal must be refreshed.
- **Simulation** · The [Winter Lab service](backend/winter.py) stores compressed sessions under separate keys in the same table. Revision checks guard against overwriting newer decisions.

[Backend infrastructure](template.yaml) · [Workflow handler](backend/bakeslot/workflow_handler.py) · [Dashboard calculations](frontend/src/kitchenMetrics.ts)

## Reliability and honest limits

**Booking integrity.** Direct reservations use DynamoDB transactions, conditional writes and idempotency keys. Recovery approval checks order versions and [rejects stale plans with HTTP 409](backend/bakeslot/recovery_handler.py).

An [earlier AWS test](https://github.com/SuryaSK-dev/bakeslot/blob/8bef8d51040cd02864f1ea74e13d2f38e080d91c/README.md#tested-not-just-claimed) sent 50 simultaneous requests for one slot. One booked, nine returned conflicts (409), one was throttled (429) and 39 returned temporary errors (503). The test found **zero overlapping bookings**. The report attributed the 503s to the account’s Lambda concurrency limit of 10. Most requests failed before reaching the booking logic, so this run gives limited evidence about throughput.

**Tests.** All 167 [backend tests](backend/tests) passed under pytest, with Moto simulating AWS services. To repeat the suite from the repository root, run `uv run --directory backend python -m pytest -q`.

**Limits**

- Live bookings model one baker, one oven and one rider. Winter Lab simulates multiple resources.
- Winter Lab uses deterministic scheduling and configurable scenarios. It uses no LLM, live weather feed or IoT data.
- Hosted staff access requires an administrator-assigned role. The emulator and stacks configured without accounts use shared demonstration access.
- BakeSlot does not process payments or send customer notifications.
- Durations, prices and capacity are assumptions that have yet to be validated with real bakers.

## Run locally

Use PowerShell from the repository root with Node.js 22.18+ or 24+, npm, Python 3.12 and uv. The emulator uses Moto and an in-memory table.

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run emulator
uv run --directory backend python ../scripts/aws_demo.py --winter
```

Open [Winter Lab](http://127.0.0.1:5297/#winter) or [Operations](http://127.0.0.1:5297/#operations). Stop with Ctrl+C. For an empty booking desk, run the last command without `--winter` and open [customer ordering](http://127.0.0.1:5294/) and [the inbox](http://127.0.0.1:5294/#bakery).

## Check the implementation

```powershell
uv run --directory backend python -m pytest -q tests/test_winter.py
node --experimental-strip-types --test frontend/tests/kitchenMetrics.test.mjs frontend/tests/orderModel.test.mjs
```

The [Winter Lab test](backend/tests/test_winter.py) checks resource overlap, step order, weather buffers and stale approvals. The [dashboard tests](frontend/tests/kitchenMetrics.test.mjs) cover downtime, closed shifts and delays across midnight. Browse the [full backend suite](backend/tests).

## API

Hosted requests use a Cognito bearer access token. Only the desk supports customer access. Demo-mode stacks use the `X-Demo-Passcode` header.

| Route | Purpose |
| --- | --- |
| `POST /winter` | Create or inspect a simulation, select a strategy, preview recovery and approve a plan |
| `POST /desk` | List, submit, approve, offer, accept, decline and advance customer requests |
| `POST /orders` | Reserve an order. Needs `Idempotency-Key`. Returns 201, 400, 401, 409 (with `next_slot`), 422 or 503 |
| `GET /schedule?date=YYYY-MM-DD` | Orders and occupied slots for a day |
| `POST /disruptions` | Preview a plan without changing reservations |
| `POST /disruptions/{id}/approve` | Apply a proposed plan atomically |
| `POST /parse-order` | Read an English or Hinglish message into order fields |

## AI tools used

- **Claude** (Anthropic): planning, code review, test design and adversarial testing.
- **Antigravity** (Google): early backend, tests and web app, reviewed and corrected by the author.
- **Codex** (OpenAI): customer and bakery workflow, operations dashboard, Winter Lab and documentation.
