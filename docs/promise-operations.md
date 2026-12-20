# A party order, one rider and a late delivery

Meera runs a one-rider kitchen. Ananya needs 24 cocoa cupcakes at 18:00 for an office party. The batch needs two trays and one trip. The order is fictional. The local run uses the reservation, recovery and workflow handlers with Moto.

## Rehearse locally

From the repository root with Python 3.12, uv, Node 22.18+ and npm:

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run emulator
uv run --directory backend python ../scripts/aws_demo.py --promises
```

Open [the local kitchen](http://127.0.0.1:5309/). No imported history or external dispatch. Stop and restart to discard changes. Use an isolated date during rehearsal.

1. Under **Start with a customer message**, choose **Try Hinglish**, then **Create AI draft**. Review the suggested product, pieces, date and time before choosing **Use draft**. Verify tomorrow at 18:00 IST. Add fictional name and address. Send to bakery.
2. Review as baker. Inspect the two trays, cooling and delivery trip, then confirm. The reservation commits conditionally. To demonstrate contention separately, use the practice date shown on the order screen at 18:00. That rider is already booked. Send an alternative and accept it in My orders.
3. With the first order selected, open **Schedule & disruption recovery**. Choose Rider, 17:30 to 18:00. Preview and approve. A stale plan needs a new preview.
4. In **My orders**, read the revised time and request a call. Leave it open for 20 seconds. In **Bakery inbox**, inspect the local alert log, open the ticket and mark follow-up complete after speaking through an existing channel. No calls are placed. Customers can also acknowledge without requesting help.
5. Open **Winter lab** and run the [separate simulation](winter-lab.md). Explain the difference between late and unscheduled requests. Simulation approval changes no bookings.

## On-device order assistant

The [menu classifier](../frontend/src/orderModel.ts) fits a nearest-neighbour model to labelled menu phrases using character trigrams and four-grams with inverse document frequency weights. It asks for a selection when the best match is weak, ambiguous or outside the menu. Date, quantity and time parsing use rules. The classifier has no access to inventory or reservations. Review all fields, dietary requests and packaging notes. Mixed orders need separate requests.

Try “Kal shaam 6 baje do dozen strawberry cupcakes chahiye”. Check for 24 berry cupcakes at 18:00 IST tomorrow. For a clarification example try “cupcakes tomorrow at 6 pm”.

The AI preview works offline after page load. Sign-in, the separate rules button, submitting the form and booking decisions need a connection. No message is sent for AI preview. This is a narrow product classifier, not a general-purpose language model.

## Why the workflow is split

```mermaid
flowchart TD
    C[Customer] -->|Message| D[Browser AI or server rules]
    D -->|Editable draft| C
    C -->|Submit| W[Workflow Lambda]
    B[Baker] -->|Approve| W
    W -->|Revision and conditional slot claims| T[(DynamoDB)]
    B -->|Preview and approve| R[Recovery Lambda]
    R -->|Versioned schedule| T
    T -->|Revised time via desk| C
    C -->|Acknowledge or request contact| W
    E[EventBridge] --> S[Step Functions]
    S -->|Inspect then recheck| M[Promise Watch Lambda]
    M -->|Read bookings and lease alerts| T
    M -->|Reason only| N[SNS staff topic]
    N --> B
    A[CloudWatch execution failure alarm] --> N
```

A missed milestone is a prompt to verify progress. A person still decides whether to reschedule. Pending requests and offers surface after 15 minutes. The local sweep runs every 15 seconds. The optional AWS workflow runs every five minutes and waits 60 seconds before rechecking when issues exist. It scans the current queue again, so newly arrived issues can be included. Alerts use a two-minute lease per reason and revision. Publication is at least once in failure scenarios. An SNS publish does not prove subscriber delivery.

## Optional AWS integrations

These switches default off in the template. The production release enables accounts and monitoring. Bedrock remains disabled pending model access. Validate them on a separate stack before using any real information. SAM lint and mocked tests do not establish cloud readiness.

| Switch | Operational setup and acceptance check |
| --- | --- |
| UseAccounts | Set true with a specific AllowedOrigin. Set frontend VITE_COGNITO_CLIENT from SignInClient and VITE_COGNITO_REGION to the pool region. Provision users by invitation. On the first sign-in, enter the temporary password and expand the invitation control to set a new password. Only staff should have custom:staff set to yes. Verify a customer cannot read another customer's order or access recovery. The backend checks the enabled pool member and subject. Old browser IDs have no automatic account migration. |
| MonitorEnabled | Set true and subscribe an authorised staff endpoint to StaffAlerts. Confirm the subscription. Rehearse overdue review, successful follow-up, failed dispatch and a failed state machine execution. Check CloudWatch. The topic carries no address or customer text. |
| IntakeModel | Choose an accessible regional Bedrock foundation model ID with Converse support. Set VITE_BEDROCK=true. Only the explicit Bedrock action sends message text. Check costs, region and privacy before enabling. Product and quantity are validated, date parsing uses rules, and no model can reserve capacity. Mixed orders require separate review. |

Each account request needs Cognito access and an administrator lookup. Reauthentication is required on expiry. No MFA challenge UI, tenant partitioning, automated customer email, payment processing or sensor feed is included. Demo access remains shared when accounts are off. Desk reads and background monitoring still scale with order history. Establish pagination, tenant isolation, retention, delivery receipts and a load budget before commercial use.

## Browser regression

Use a fresh emulator with both --promises and --fresh on 5310 for each smoke test. With Chrome installed, install playwright-core under frontend/node_modules/.qa and run the following from a second terminal.

```powershell
npm.cmd install --prefix frontend/node_modules/.qa --no-save playwright-core@1.66.1
node scripts/promise_smoke.cjs
```

The test books against loopback only. It checks a 390-pixel viewport and the recovery callback path. Physical devices and real AWS integrations need separate verification.

