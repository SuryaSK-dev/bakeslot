import { X } from "lucide-react";
import { useEffect } from "react";

interface HowItWorksDrawerProps {
  open: boolean;
  onClose: () => void;
}

export function HowItWorksDrawer({ open, onClose }: HowItWorksDrawerProps) {
  useEffect(() => {
    if (!open) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        onClose();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="drawer-backdrop" onClick={onClose} role="presentation">
      <aside
        className="drawer-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="how-it-works-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="drawer-head">
          <div>
            <p className="eyebrow">Architecture</p>
            <h2 id="how-it-works-title" className="panel-title">
              How BakeSlot works
            </h2>
          </div>
          <button
            type="button"
            className="icon-toggle"
            aria-label="Close architecture drawer"
            onClick={onClose}
          >
            <X size={18} strokeWidth={1.5} aria-hidden="true" />
          </button>
        </div>

        <p className="muted-note">
          Every promise on the board passes through backwards constraint scheduling and an atomic
          single-table transaction—so two customers can never claim the same 15-minute baker,
          oven, or rider slot.
        </p>

        <div className="arch-diagram-wrap">
          <svg
            viewBox="0 0 460 250"
            className="arch-diagram"
            role="img"
            aria-label="BakeSlot AWS architecture: Amplify frontend calls API Gateway, which routes to Python Lambda handlers backed by Amazon DynamoDB."
          >
            <defs>
              <marker
                id="arch-arrow"
                viewBox="0 0 10 10"
                refX="8"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path d="M 0 1 L 8 5 L 0 9 z" fill="#2F6B4F" />
              </marker>
            </defs>

            {/* Row 1: Amplify -> API Gateway */}
            <rect x="14" y="20" width="184" height="58" rx="8" fill="#FFFFFF" stroke="#E6DFD0" />
            <text x="28" y="42" fontSize="10" fontWeight="500" fill="#5E7068" letterSpacing="1.2">
              FRONTEND
            </text>
            <text x="28" y="61" fontSize="14" fontWeight="500" fill="#23352E">
              AWS Amplify (React)
            </text>

            <line
              x1="198"
              y1="49"
              x2="254"
              y2="49"
              stroke="#2F6B4F"
              strokeWidth="1.5"
              markerEnd="url(#arch-arrow)"
            />

            <rect x="262" y="20" width="184" height="58" rx="8" fill="#FFFFFF" stroke="#E6DFD0" />
            <text x="276" y="42" fontSize="10" fontWeight="500" fill="#5E7068" letterSpacing="1.2">
              EDGE · CORS · 10 RPS
            </text>
            <text x="276" y="61" fontSize="14" fontWeight="500" fill="#23352E">
              Amazon API Gateway
            </text>

            {/* Branch arrows down to Lambdas */}
            <path
              d="M 354 78 L 354 102 L 106 102 L 106 118"
              fill="none"
              stroke="#2F6B4F"
              strokeWidth="1.5"
              markerEnd="url(#arch-arrow)"
            />
            <path
              d="M 354 78 L 354 118"
              fill="none"
              stroke="#2F6B4F"
              strokeWidth="1.5"
              markerEnd="url(#arch-arrow)"
            />

            {/* Left Lambda: /parse-order */}
            <rect x="14" y="124" width="182" height="54" rx="8" fill="#DCEBF7" stroke="#A9CCE8" />
            <text x="26" y="144" fontSize="9.5" fontWeight="500" fill="#2F5F8A" letterSpacing="0.8">
              STATELESS LAMBDA
            </text>
            <text x="26" y="163" fontSize="12.5" fontWeight="500" fill="#23352E">
              POST /parse-order
            </text>

            {/* Right Lambda: core engine */}
            <rect x="212" y="124" width="234" height="54" rx="8" fill="#DDEFE3" stroke="#A9CDB5" />
            <text x="224" y="144" fontSize="9.5" fontWeight="500" fill="#2F6B4F" letterSpacing="0.8">
              SCHEDULER &amp; RECOVERY LAMBDAS
            </text>
            <text x="224" y="163" fontSize="12" fontWeight="500" fill="#23352E">
              /orders · /schedule · /disruptions
            </text>

            {/* Arrow from core Lambdas to DynamoDB */}
            <line
              x1="329"
              y1="178"
              x2="329"
              y2="196"
              stroke="#2F6B4F"
              strokeWidth="1.5"
              markerEnd="url(#arch-arrow)"
            />

            {/* DynamoDB node */}
            <rect x="14" y="200" width="432" height="42" rx="8" fill="#FFFFFF" stroke="#2F6B4F" />
            <text x="28" y="225" fontSize="13" fontWeight="500" fill="#23352E">
              Amazon DynamoDB — Single Table (TransactWriteItems + GSI1)
            </text>
          </svg>
        </div>

        <div className="drawer-notes">
          <div className="drawer-note-item">
            <span className="eyebrow">01 · Backwards 15-minute packing</span>
            <p>
              Working backwards from delivery time (IST): Rider (30m) → Decorate (45m, max 2h gap)
              → Cool (60m) → Bake (45m) → Prep (30m).
            </p>
          </div>
          <div className="drawer-note-item">
            <span className="eyebrow">02 · Atomic slot reservation</span>
            <p>
              One DynamoDB transaction writes the order, idempotency key, and every 15-minute slot
              with <code>attribute_not_exists(PK)</code>. Concurrent collisions re-check capacity
              or return the next free slot.
            </p>
          </div>
          <div className="drawer-note-item">
            <span className="eyebrow">03 · Disruption preview &amp; 409 guard</span>
            <p>
              Reporting an outage computes a recovery proposal without altering live bookings.
              Approving swaps old and new slots atomically—or rejects with 409 if the schedule moved.
            </p>
          </div>
        </div>
      </aside>
    </div>
  );
}
