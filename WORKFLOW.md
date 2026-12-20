# BakeSlot | The office party order

## Local operations review

Run the following from the project root with frontend dependencies and the backend uv environment installed.

```powershell
npm.cmd --prefix frontend run emulator
uv run --directory backend python ../scripts/aws_demo.py --review
```

Open [Operations](http://127.0.0.1:5295/#operations) and select Practice. The emulator creates three reservations and one competing request four days ahead through the workflow handler. Preview a rider outage from 17:30 to 18:00. Restarting the emulator discards changes. The optional local snapshot file lives in the ignored .aws-sam directory. To refresh it, run `backend\.venv\Scripts\python.exe scripts/review_data.py 2026-12-18 2026-12-19` with authorized AWS read access. Only scheduling fields are copied and identifiers are replaced. Historical data stays outside the frontend bundle.

Capacity uses booked quarter-hours divided by staffed hours minus outages. Downtime sums unavailable resource minutes. The delivery book uses the scheduled delivery day. Review and offer counts use the originally requested day. At-risk counts include AtRisk and Unfulfillable records only. The work queue is a plan, not a live sensor reading. Delay sums the time shift for rescheduled deliveries, including overnight changes. Follow-up counts orders, not unique people.

A customer organising a Christmas party needs 24 cupcakes delivered together. One trip can carry the order, but one oven tray holds only 12. A second customer requests another dozen for the same time. The baker needs to know which work can overlap, who gets the rider and whether the second customer accepts a later delivery.

## Integrated AWS workflow

```mermaid
flowchart LR
  C[Customer browser] -->|Request or accept| H[API Gateway and Workflow Lambda]
  B[Bakery inbox] -->|Approve, decline or advance| H
  H -->|Conditional writes| D[(DynamoDB single table)]
  B -->|Preview and approve| A[Recovery Lambda]
  A -->|Versions and slot ownership| D
  B --> T[Schedule Lambda]
  T --> D
  H --> P[Capacity planner]
  P --> Q[Scale recipe by tray count]
  Q --> S[Schedule backwards]
  S -->|Conflict| N[Search later slots]
  S -->|Fits| R[Review proposal]
  N --> R
  R --> B
  H -->|On desk reads and decisions| W[Recheck outstanding offers]
  W -->|Conditional revision check| D
  D -->|Poll via desk API| C
  D -->|Poll via desk API| B
```

This is a deterministic planning agent. It receives structured requests, calculates the workload, checks the committed calendar, proposes an alternative when necessary and revisits open offers on desk reads and decisions. The baker chooses whether to commit or offer another time. An initial counteroffer requires acceptance by the submitting browser. For disruptions after confirmation the baker approves changes directly. Check with affected customers before approval. No language model, background messaging service or payment provider is involved.

## Recording the workflow

1. Open the customer and bakery tabs side by side. Use an empty future day. Enter a fictional company, address and packing note. Order 24 cocoa cupcakes for 18:00. The quote is ₹2,280 at the illustrative price of ₹95 each.
2. Show the incoming request in the bakery inbox. Inspect the two oven runs, cooling, decoration and ride. Confirm. The customer sees the change on the next poll.
3. Use a private window for another customer. Send 12 for 18:00. The rider is booked, so the planner proposes 18:30 on an otherwise empty calendar. Send the alternative. The second customer can decline or accept.
4. For a harder case, before acceptance, confirm a third request for 18:30. The planner automatically returns the displaced offer to review. Open its history, send the revised proposal and accept it.
5. Mark production, packing, dispatch and delivery from the bakery. These are manual demo milestones. The customer sees each event in order.

## Decisions and limits

- The server derives prices and work from the product and quantity. A request ID deduplicates identical submissions. Booking decisions reload consistent DAY slot records and verify the submitted state and plan. The DESK revision, ORDER record and slot claims commit together. Production milestones increment the ORDER version so a concurrent outage approval cannot silently overwrite progress. Proposed slots remain unreserved. A rejected stale action requires another review.
- Cupcakes use trays of 12, cakes use one per tray, with up to six trays of one product per request. Prep takes 15 minutes plus 15 per tray. A cupcake tray bakes for 30 minutes and needs 15 minutes of decoration. A cake takes 45 minutes for each. The whole batch cools after its last tray for 30 or 60 minutes respectively. One 30-minute trip serves one address. Prices, durations and carrying capacity are assumptions to validate with bakers.
- The planner conservatively reserves sequential oven runs. It does not optimise mixed recipes, routes, ingredient availability, staff shifts or batching across customers. Instructions are shown for human review. The app does not infer allergens from notes.
- The shared passcode allows switching roles. A browser UUID filters customer views. Neither provides production tenant isolation. Use fictional details. Active inbox and tracking tabs poll every five seconds. The DESK partition is read in full, suitable for a small demo. Paginate and partition by kitchen before scaling. Legacy /orders bookings appear on the schedule and compete for capacity but have no customer inbox record.

## Release order

1. Run the backend tests, SAM validation and SAM build. Confirm the change set retains the existing table and API. Deploy the backend first with the existing stack parameters and region. Never include local SQLite data in the bundle.
2. Check that an authenticated POST /desk list succeeds against the target API. Keep the original frontend until this succeeds. The existing schedule reads an eventually consistent index, so refresh if a new order takes a moment to appear.
3. Build the production frontend with VITE_API_URL set to the stack endpoint using npm run build in frontend. Publish frontend/dist to Amplify. Never publish dist-emulator. Test a fictional order on an isolated demonstration date.
4. The SQLite prototype is retained for comparison. Its workflow.sqlite file is in the repository root and is not imported into AWS. The emulator resets when stopped. No migration of legacy orders is required.

## Future production improvements

```mermaid
flowchart TB
  Web[Customer and bakery views on Amplify] --> Auth[Cognito sign-in]
  Web --> Gateway[API Gateway with role checks]
  Auth --> Gateway
  Gateway --> Workflow[Order workflow Lambda]
  Workflow --> Planner[Shared Python scheduler]
  Workflow -->|Order version, idempotency, slot claims, event| Table[(DynamoDB)]
  Table --> Streams[DynamoDB Streams]
  Streams --> Watch[Recheck affected offers and notify]
  Watch -->|Conditional state update| Table
  Watch --> Notify[Opt-in customer notifications]
```

Keep the existing AWS routes stable. Introduce a separate versioned workflow API. Derive kitchen and customer access from authenticated membership. Persist the new order state and an event in the same transaction as the resource claims. Check transaction size before acceptance. Make stream consumers idempotent by order and version, filter for relevant transitions and route failed events for review. Treat notification delivery separately from booking success. Revalidate every offer synchronously at acceptance even if the event consumer is delayed. Add separate customer consent for post-booking delays if the bakery requires it.
