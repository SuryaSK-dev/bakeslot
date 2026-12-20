import { Impact } from "../Impact";
import { duration } from "../kitchenMetrics";
import { AlertTriangle, ArrowRight } from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { ApiError, approveDisruption, createDisruption } from "../api";
import type { DisruptionPlan, Resource, ScheduleOrder } from "../types";
import {
  buildCustomerRecoveryMessage,
  buildIstIso,
  buildTimeOptions,
  formatDateIST,
  formatProductName,
  formatTimeIST,
  reasonLabel,
} from "../utils";
import { CopyButton } from "./CopyButton";

interface DisruptionPanelProps {
  selectedDate: string;
  passcode: string;
  orders: ScheduleOrder[];
  onPreviewChange: (plan: DisruptionPlan | null) => void;
  onPlanApproved: (approvedPlan: DisruptionPlan) => void;
  onNotify: (message: string) => void;
}

const RESOURCE_OPTIONS: Array<{ value: Resource; label: string }> = [
  { value: "BAKER", label: "Baker" },
  { value: "OVEN", label: "Oven" },
  { value: "RIDER", label: "Rider" },
];

export function DisruptionPanel({
  selectedDate,
  passcode,
  orders,
  onPreviewChange,
  onPlanApproved,
  onNotify,
}: DisruptionPanelProps) {
  const startOptions = useMemo(() => buildTimeOptions(6, 20), []);
  const endOptions = useMemo(() => buildTimeOptions(6, 21).filter((t) => t > "06:00"), []);

  const [resource, setResource] = useState<Resource>("OVEN");
  const [startTime, setStartTime] = useState("14:00");
  const [endTime, setEndTime] = useState("16:00");

  const [planning, setPlanning] = useState(false);
  const [approving, setApproving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [staleWarning, setStaleWarning] = useState<string | null>(null);
  const [plan, setPlan] = useState<DisruptionPlan | null>(null);

  useEffect(() => {
    setPlan(null);
    setError(null);
    setStaleWarning(null);
    onPreviewChange(null);
  }, [selectedDate, resource, startTime, endTime, passcode, onPreviewChange]);

  const productByOrder = useMemo(() => {
    const map = new Map<string, string>();
    for (const o of orders) {
      map.set(o.order_id, o.product);
    }
    return map;
  }, [orders]);

  async function runDisruptionProposal() {
    if (!passcode.trim()) {
      setError("Enter the demo passcode in the top bar before reporting a disruption.");
      return;
    }
    if (endTime <= startTime) {
      setError("Outage end time must be after start time.");
      return;
    }

    setPlan(null);
    onPreviewChange(null);
    setPlanning(true);
    setError(null);
    setStaleWarning(null);

    try {
      const created = await createDisruption(
        {
          resource,
          start: buildIstIso(selectedDate, startTime),
          end: buildIstIso(selectedDate, endTime),
        },
        passcode,
      );
      setPlan(created);
      onPreviewChange(created);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(
          err.status === 401
            ? "That demo passcode didn’t match — check the passcode box above and try again."
            : err.message,
        );
      } else {
        setError("Failed to generate recovery plan.");
      }
    } finally {
      setPlanning(false);
    }
  }

  function handlePropose(event: FormEvent) {
    event.preventDefault();
    void runDisruptionProposal();
  }

  async function handleApprove() {
    if (!plan) return;
    if (!passcode.trim()) {
      setError("Enter the demo passcode in the top bar before approving.");
      return;
    }

    setApproving(true);
    setError(null);
    setStaleWarning(null);

    try {
      const approved = await approveDisruption(plan.plan_id, passcode);
      setPlan(approved);
      onPreviewChange(null);
      onPlanApproved(approved);
      onNotify("Recovery plan applied");
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setStaleWarning(
          "This recovery plan became stale (schedule changed or a step time passed). Nothing was modified — recalculate a fresh plan.",
        );
        onPreviewChange(null);
        onPlanApproved(plan);
      } else if (err instanceof ApiError) {
        setError(
          err.status === 401
            ? "That demo passcode didn’t match — check the passcode box above and try again."
            : err.message,
        );
      } else {
        setError("Failed to approve recovery plan.");
      }
    } finally {
      setApproving(false);
    }
  }

  return (
    <section className="panel-card" aria-labelledby="disruption-heading">
      <div className="panel-head">
        <div>
          <p className="eyebrow">Emergency Recovery</p>
          <h2 id="disruption-heading" className="panel-title">
            Disruption desk
          </h2>
        </div>
        <span className="meta-pill tabular">{selectedDate}</span>
      </div>

      <form onSubmit={handlePropose}>
        <fieldset disabled={planning || approving} className="form-stack" style={{border:0,padding:0,minWidth:0}}>
          <legend>Outage window</legend>
        <div className="field">
          <span className="field-label" id="disruption-resource-label">
            Unavailable resource
          </span>
          <div className="segmented" role="radiogroup" aria-labelledby="disruption-resource-label">
            {RESOURCE_OPTIONS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                role="radio"
                aria-checked={resource === opt.value}
                className="seg-btn"
                onClick={() => setResource(opt.value)}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <div className="field-grid-2">
          <label className="field">
            <span className="field-label">Outage start</span>
            <select value={startTime} onChange={(e) => setStartTime(e.target.value)}>
              {startOptions.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </label>

          <label className="field">
            <span className="field-label">Outage end</span>
            <select value={endTime} onChange={(e) => setEndTime(e.target.value)}>
              {endOptions.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </label>
        </div>

        <button type="submit" className="btn btn-secondary" disabled={planning}>
          {planning ? "Calculating plan..." : "Preview recovery plan"}
        </button>
        </fieldset>
      </form>

      {error && (
        <div className="notice notice-err" role="alert">
          <span>{error}</span>
        </div>
      )}

      {staleWarning && (
        <div className="notice notice-warn" role="alert">
          <div className="notice-copy">
            <strong>Stale plan (409)</strong>
            <span>{staleWarning}</span>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void runDisruptionProposal()}
            disabled={planning}
          >
            Recalculate
          </button>
        </div>
      )}

      {plan && (
        <div className="form-stack">
          <hr className="hairline-rule" />

          <div className="comparison-top">
            <div>
              <strong className="tabular">
                {plan.outage.resource} · {formatTimeIST(plan.outage.start)} –{" "}
                {formatTimeIST(plan.outage.end)}
              </strong>
              <p className="muted-note">
                {plan.changes.length} affected · {plan.unaffected_order_ids.length} unaffected
              </p>
            </div>
            <span
              className={`meta-pill ${
                plan.status === "Approved" ? "meta-pill-ok" : "meta-pill-warn"
              }`}
            >
              {plan.status}
            </span>
          </div>

          <Impact plan={plan}/>
          {!plan.can_apply && (
            <div className="notice notice-err" role="alert">
              <AlertTriangle size={16} strokeWidth={1.5} aria-hidden="true" />
              <div className="notice-copy">
                <strong>Cannot apply atomically</strong>
                <span>
                  {plan.can_apply_reason ??
                    "This plan exceeds DynamoDB's 100-item transaction limit."}
                </span>
              </div>
            </div>
          )}

          {plan.changes.length === 0 ? (
            <p className="muted-note">
              No existing orders are affected. Approving will block the free{" "}
              {plan.outage.resource.toLowerCase()} slots in this window.
            </p>
          ) : (
            <div className="comparison-list">
              {plan.changes.map((change) => {
                const product = productByOrder.get(change.order_id) ?? "cake";
                const customerMsg = buildCustomerRecoveryMessage(
                  change,
                  product,
                  plan.outage.resource,
                );
                const pillClass =
                  change.outcome === "KEPT_PROMISE"
                    ? "meta-pill-ok"
                    : change.outcome === "RESCHEDULED"
                      ? "meta-pill-warn"
                      : "meta-pill-err";

                return (
                  <div key={change.order_id} className="comparison-entry">
                    <div className="comparison-top">
                      <strong>{formatProductName(product)}</strong>
                      <span className={`meta-pill ${pillClass}`}>
                        {change.outcome.replace("_", " ")}
                      </span>
                    </div>

                    <div className="comparison-times">
                      <div>
                        <div className="eyebrow">Before</div>
                        <div className="tabular">
                          {formatDateIST(change.promised_due)} ·{" "}
                          {formatTimeIST(change.promised_due)}
                        </div>
                        <div className="muted-note tabular">
                          Bake {formatTimeIST(change.old_schedule.bake.start)}–
                          {formatTimeIST(change.old_schedule.bake.end)}
                        </div>
                      </div>

                      <ArrowRight
                        size={16}
                        strokeWidth={1.5}
                        className="arrow-muted"
                        aria-hidden="true"
                      />

                      <div>
                        <div className="eyebrow">After</div>
                        {change.new_due && change.new_schedule ? (
                          <>
                            <div className="tabular">
                              {formatDateIST(change.new_due)} · {formatTimeIST(change.new_due)}
                            </div>
                            <div className="muted-note tabular">
                              Bake {formatTimeIST(change.new_schedule.bake.start)}–
                              {formatTimeIST(change.new_schedule.bake.end)}
                            </div>
                          </>
                        ) : (
                          <div className="text-err">
                            Unfulfillable
                            {change.reason ? ` (${reasonLabel(change.reason)})` : ""}
                          </div>
                        )}
                      </div>
                    </div>

                    {change.new_schedule && <div className="step-shifts">
                      {change.new_due && change.outcome==="RESCHEDULED" &&
                        <strong>Delivery delayed by {duration((Date.parse(change.new_due)-Date.parse(change.promised_due))/60000)}</strong>}
                      {(["prep","bake","decorate","ride"] as const).map(step=>{
                        const before=change.old_schedule[step].start;
                        const after=change.new_schedule![step].start;
                        if(before===after) return null;
                        return <div key={step}><span>{formatProductName(step)}</span>
                          <span>{formatTimeIST(before)} → {formatTimeIST(after)}</span></div>;
                      })}
                    </div>}
                    <div className="quote-copy-row">
                      <p>{customerMsg}</p>
                      <CopyButton
                        text={customerMsg}
                        onCopied={() => onNotify("Customer update copied")}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {plan.status === "Proposed" && (
            <button
              type="button"
              className="btn btn-primary"
              disabled={!plan.can_apply || approving}
              onClick={() => void handleApprove()}
            >
              {approving ? "Applying atomically..." : "Approve recovery plan"}
            </button>
          )}
        </div>
      )}
    </section>
  );
}
