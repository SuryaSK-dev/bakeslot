# BakeSlot

**Kitchen Watch** · [Run the office party walkthrough](docs/promise-operations.md) for customer message intake, kitchen monitoring and delivery follow-up. The hosted release uses Cognito and scheduled monitoring. Create AI draft matches menu products in your browser using a small TF-IDF classifier. Quantity and IST delivery details use parsing rules. Bedrock remains disabled.

**Can a bakery promise 6 PM on Christmas Eve?** Two cakes can fit in the oven and still compete for the same rider. BakeSlot works backwards from delivery, checks each kitchen step and helps the baker propose a time the customer can accept.

**Winter Hacks 2026 · WeMakeDevs × AWS** &nbsp; | &nbsp; [@SuryaSK-dev](https://github.com/SuryaSK-dev)

[Open Winter Lab](https://bakeslot.amplify.app/#winter) · [Customer orders](https://bakeslot.amplify.app/) · [Bakery inbox](https://bakeslot.amplify.app/#bakery) · [Operations](https://bakeslot.amplify.app/#operations)

The hosted app requires an invited account. Use a staff account for the bakery and Winter Lab. For a private walkthrough, [run locally](#run-locally) with fictional details.

## Try the Christmas Eve rush

1. In **Rush simulator**, select Generated demand with 50 requests, seed 24, three bakers, two ovens and three riders. Choose **Run comparison**.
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

## Follow a customer order

For the [office party walkthrough](WORKFLOW.md), request 24 cupcakes at 18:00, then request another dozen for the same time. Watch the decision move between two views.

| View | What to check |
| --- | --- |
| Customer | Submit a bulk request, review an alternative time and follow progress in My orders. |
| Bakery inbox | Inspect the step-by-step capacity checks, approve a feasible request or offer another time. |
| Operations | Review booked capacity, downtime and orders needing attention for the selected day. |
| Disruption recovery | Preview an unavailable baker, oven or rider. Check delivery changes and follow-ups before approving. |

The booking desk models one baker, one oven and one rider. Winter Lab explores multiple resources with simulated weather and a replay clock. The English and Hinglish [message parser](backend/bakeslot/parser.py) uses rules to extract fields. A person confirms the order.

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

**Demo video:** [VIDEO LINK TO BE ADDED]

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
