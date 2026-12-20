# BakeSlot

**Can I still promise 6 pm on Christmas Eve?**

Two WhatsApp messages arrive for the same Christmas Eve delivery. There is room in the oven for both cakes, but only one rider. BakeSlot checks the whole journey before a home baker or small bakery commits to a time. If equipment fails, it shows which deliveries can stay on time and which customers need a call.

**Try the integrated workflow.** Open customer ordering beside the bakery inbox. Book 24 cupcakes for 18:00. In Schedule & disruption recovery, preview a rider outage from 17:30 to 18:00 and approve. Check My orders for the revised time. See the [demo and release guide](WORKFLOW.md).

### Run the AWS handlers locally

From the repository root with Node, uv and Python 3.12 installed, run the following commands in PowerShell. The emulator binds only to loopback and uses a temporary in-memory DynamoDB table.

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run emulator
uv run --directory backend python ../scripts/aws_demo.py
```

Open [ordering](http://127.0.0.1:5294/) and the [bakery inbox](http://127.0.0.1:5294/#bakery). Use fictional details. The hosted demo requires the shared passcode. The emulator supplies a temporary credential internally.

Built for **Winter Hacks (WeMakeDevs x AWS, Bharat Builds)**, 17 to 20 Dec 2026.

- **Live app:** https://bakeslot.amplify.app (demo passcode provided in the submission notes)
- **Demo video:** [ADD YOUTUBE LINK]
- **Region:** AWS ap-south-1 (Mumbai)

## The problem

A baker has one oven, one baker and one rider. A chocolate cake needs prep, 45 minutes of baking, an hour of cooling, decorating and a ride. Two customers asking for 6 PM cannot both be served, but nothing in WhatsApp tells the baker that. BakeSlot makes the answer honest and instant.

## What it does

1. **Promise check and book.** A customer asks for a delivery time. BakeSlot schedules backwards from that time and reserves every step's slots atomically, or refuses and offers the next free time.
2. **No double booking, even under load.** Slots are claimed with DynamoDB conditional writes inside one transaction.
3. **Safe retries.** An `Idempotency-Key` makes a repeated request return the same order instead of a second booking.
4. **Disruption recovery.** The baker reports an outage (BAKER, OVEN or RIDER, from time to time). BakeSlot proposes a plan, nothing changes until the baker approves, and a stale plan is rejected.
5. **English and Hinglish message reader.** "kal shaam 6 baje chocolate cake, eggless" fills the order form. It is rule-based (no paid AI service): whenever it is unsure it leaves the field empty and highlights it, and it never books by itself.
6. **Customer messages.** Copy-ready confirmation and delay messages that use the product and time, not an order ID.

## Architecture

```mermaid
flowchart LR
    A[AWS Amplify] -->|Static files| B[React app on phone or laptop]
    B -->|HTTPS + passcode header| G[API Gateway<br/>HTTP API]
    B -->|Static files only| C[Service worker cache]
    G --> W[Workflow Lambda /desk]
    W -->|Requests, reservations and progress| D
    G --> O[Lambda: Orders<br/>POST /orders]
    G --> S[Lambda: Schedule<br/>GET /schedule]
    G --> R[Lambda: Recovery<br/>POST /disruptions<br/>POST /disruptions/id/approve]
    G --> P[Lambda: Parser<br/>POST /parse-order]
    O -->|Conditional transaction| D[(DynamoDB<br/>single table)]
    S -->|Day index and slot query| D
    R -->|Proposal then guarded approval| D
```

| AWS service | Used for |
| --- | --- |
| Amplify | Hosting the web app |
| API Gateway (HTTP API) | Public API with throttling and CORS |
| Lambda (Python 3.12) | Workflow, orders, schedule, recovery and parser functions, each with least-privilege IAM |
| DynamoDB | Orders, slot claims, idempotency keys and recovery plans |
| CloudFormation / SAM | The whole backend as code (`template.yaml`) |

## How the booking guarantee works

```mermaid
sequenceDiagram
    participant C as Client
    participant L as Orders Lambda
    participant D as DynamoDB
    C->>L: POST /orders (due, Idempotency-Key)
    L->>D: Read the day's slots
    L->>L: Schedule backwards from due time
    L->>D: TransactWriteItems (order + key + every slot)<br/>each put needs attribute_not_exists
    alt every slot was free
        D-->>L: committed
        L-->>C: 201 confirmed + schedule
    else a slot was taken
        D-->>L: cancelled, nothing written
        L-->>C: 409 + next free time
    end
```

- **Single table keys:** `ORDER#id`, `IDEM#key`, `DAY#date` with `RESOURCE#HHMM` per 15-minute slot, `PLAN#id`.
- **Steps:** prep 30 min (baker), bake 45 (oven), cool 60 (needs no resource), decorate 45 (baker), ride 30 (rider). Slots are 15 minutes.
- **Hours:** baker and oven 06:00 to 21:00, rider 09:00 to 21:00 (IST).
- **Recovery approval** is also one transaction: every changed slot is claimed conditionally and each order is updated with optimistic version checks. If anything changed since the proposal, nothing is applied (409). Plans needing more than DynamoDB's 100-item transaction limit are flagged `can_apply: false` up front.

## API

All routes need the `X-Demo-Passcode` header.

| Route | Purpose |
| --- | --- |
| `POST /desk` | List, submit, approve, offer, accept, decline and advance customer requests |
| `POST /orders` | Reserve an order. Needs `Idempotency-Key`. Returns 201, 400, 401, 409 (with `next_slot`), 422 or 503 |
| `GET /schedule?date=YYYY-MM-DD` | Orders and occupied slots for a day |
| `POST /disruptions` | Propose a recovery plan (changes nothing) |
| `POST /disruptions/{id}/approve` | Apply a proposed plan atomically |
| `POST /parse-order` | Read an English or Hinglish message into order fields |

## Tested, not just claimed

- **159 automated tests** (scheduler, reservations, recovery, parser, IAM and CORS checks).
- **Concurrency test on real AWS** (`scripts/load_test.py`): 50 simultaneous requests for the same delivery time gave **exactly one confirmed order, zero overlapping bookings** in DynamoDB. The other responses were 9 refusals (409), 1 throttle (429) and 39 temporary errors (503). The 503s come from this new AWS account's Lambda concurrency limit of 10, so most requests were rejected before reaching the booking logic. A quota increase was requested and declined for now.
- **Bugs found by review and fixed with tests first**, for example an outage during a ride or decoration that wrongly reported "still on schedule", and a parser that read "6:30 pm ... 2 kg" as 2 PM.

## Run it yourself

```bash
# backend (needs AWS credentials and the SAM CLI)
sam build
sam deploy --guided        # choose a passcode of 6+ characters

# tests
(cd backend && uv run pytest)

# frontend
cd frontend
cp .env.example .env.local   # set VITE_API_URL to the ApiEndpoint output
npm install && npm run dev
```

## Install on your phone

Open the production build over HTTPS. On iPhone, use Safari → Share → Add to Home Screen. On Android, open the Chrome menu and choose Install app or Add to Home screen. Open the icon and enter the demo passcode for live data. The static shell can reopen offline after caching. Live orders, parsing and recovery require a connection.

For local checks, run `npm run build` then `npm run preview` from `frontend`. The build generates the service worker in `dist`. Publish the entire directory together.

## Assumptions and limits

- One baker, one oven and one rider. The desk supports six trays per request. The original /orders route still books one cake. Durations and working hours are assumptions in code, not measured from a real kitchen.
- The passcode is a shared demo passcode, not production authentication. A real version would use per-baker sign-in.
- The message reader handles common English and Hinglish patterns; it deliberately asks instead of guessing, and it is not a general language model.
- API Gateway throttling is set to 10 requests per second (burst 20) to keep the demo within free-tier limits.

## AI tools used

- **Codex (OpenAI)** helped build the mobile experience, scheduler example, architecture guide and verification checks.

- **Claude** (Anthropic): planning, code review, test design and adversarial testing.
- **Antigravity** (Google): code generation for the backend, tests and web app, reviewed and corrected as described above.

## Team

[ADD NAME AND GITHUB: SuryaSK-dev]
