# BakeSlot | From a message to a delivery commitment

A kitchen can have idle oven time and still be unable to deliver. Work backwards from the customer's deadline. Every occupied quarter-hour belongs to a resource. Cooling consumes elapsed time without claiming the oven or the baker.

## Christmas Eve, 10 am IST

The [example generator](scripts/festive_example.py) runs the production scheduler against a fresh in-memory calendar. It tries 18:00 twice, asserts the conflict, takes the next feasible time and runs each outage independently against those bookings. It never calls AWS. Regenerate from the repository root in PowerShell after setting up the backend environment.

```powershell
$env:PYTHONPATH = "backend"
backend\.venv\Scripts\python.exe scripts/festive_example.py
git diff -- frontend/src/example.ts
```

| Scenario | Chocolate | Vanilla | Decision |
| --- | --- | --- | --- |
| Both ask for 18:00 | Ride 17:30–18:00 | Ride 18:00–18:30 | Ask vanilla customer about 18:30 |
| Oven unavailable 15:00–16:00 | Start prep at 13:00 instead of 14:30 | Unchanged | Keep both deadlines |
| Rider unavailable 17:30–18:00 | Deliver at 19:00 | Unchanged | Confirm the delay with the chocolate customer |

The rider example protects the unaffected 18:30 booking. The scheduler considers affected orders in deadline order. This heuristic does not guarantee a global minimum delay. Starting the simulation later can remove options because earlier work cannot be scheduled in the past.

## Recovery and consistency

```mermaid
sequenceDiagram
    actor Baker
    participant App as React
    participant API as Gateway + Recovery Lambda
    participant DB as DynamoDB
    Baker->>App: Report resource and downtime
    App->>API: POST /disruptions
    API->>DB: Query day index and occupied slots
    API->>API: Fix reusable work, block outage, replan
    API->>DB: Save Proposed plan only
    API-->>App: Changes, draft messages, can_apply
    alt Plan exceeds 100 transaction actions
        App-->>Baker: Block approval and show reason
    else Baker reviews and approves
        App->>API: POST /disruptions/{id}/approve
        API->>API: Check timing and plan state
        API->>DB: Conditional transaction for plan, orders and slots
        alt Stale version, ownership or plan state
            API-->>App: 409, request a fresh plan
        else Commit succeeds
            API-->>App: Approved
            App->>API: Refresh via schedule route
        end
    end
```

- **Write authority.** A normal cake claims 2 prep, 3 bake, 3 decorate and 2 ride slots. The order and retry record bring that booking to 12 writes in one transaction. Two different keys can compete for a slot. Only a successful commit warrants confirmation.
- **Read model.** The day index is eventually consistent. A strongly consistent slot query and the index query do not form one snapshot. A new confirmation can briefly precede its ledger row. Refresh before investigating a missing row. The browser ignores late schedule responses from earlier requests.
- **Retry boundary.** Reuse the same key and payload after an uncertain booking response. A changed payload with the same key returns 422. Check the ledger before starting over after a reload because the in-memory key is lost.
- **Offline boundary.** The build hashes a static file list. The service worker handles only allowlisted same-origin GET paths. No offline booking queue exists. Parsing is rule-based and the parser Lambda has no table permissions.
- **Deployment boundary.** This demo models a single kitchen with one shared passcode. Before onboarding independent shops, authenticate staff, derive kitchen identity server-side, scope every table and index key by kitchen, and test cross-kitchen isolation. Validate recipes, hours and rider travel assumptions with bakers.

## Three-minute recording plan

| Time | Show | Evidence |
| --- | --- | --- |
| 0:00–0:20 | Two Christmas Eve requests for 6 pm | Point to the single rider and explain the cost of a late party cake |
| 0:20–0:55 | On an empty future day, parse “kal shaam 6 baje chocolate cake, eggless” | Review the fields, reserve and trace prep through delivery |
| 0:55–1:25 | Request vanilla at the same time | Show the conflict, ask about the alternative and book it |
| 1:25–2:10 | Preview a rider outage from 17:30 to 18:00 | Compare old and new times, review the customer draft, approve and refresh |
| 2:10–2:45 | Show the AWS stack, Lambda names and redacted DynamoDB slot rows | Explain conditional claims, retry keys and stale approvals |
| 2:45–3:00 | Return to the two deliveries | Explain which customer needs a message and what stayed on time |

Use synthetic orders in an isolated demo kitchen. Keep account identifiers, passcodes, headers and customer data out of frame. Record the live flow separately from the labelled simulation. The earlier load test in the README demonstrates contention handling with many temporary failures. It does not establish production throughput.
