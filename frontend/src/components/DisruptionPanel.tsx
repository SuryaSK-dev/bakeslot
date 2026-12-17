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
  onPlanApproved: () => void;
}

export function DisruptionPanel({ selectedDate, passcode, orders, onPlanApproved }: DisruptionPanelProps) {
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
  }, [selectedDate]);

  const productByOrder = useMemo(() => {
    const map = new Map<string, string>();
    for (const o of orders) {
      map.set(o.order_id, o.product);
    }
    return map;
  }, [orders]);

  async function runDisruptionProposal() {
    if (!passcode.trim()) {
      setError("Enter the demo passcode above before reporting a disruption.");
      return;
    }
    if (endTime <= startTime) {
      setError("Outage end time must be after start time.");
      return;
    }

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
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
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
      setError("Enter the demo passcode above before approving.");
      return;
    }

    setApproving(true);
    setError(null);
    setStaleWarning(null);

    try {
      const approved = await approveDisruption(plan.plan_id, passcode);
      setPlan(approved);
      onPlanApproved();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setStaleWarning(
          "This recovery plan became stale (the schedule changed or a step time passed). Nothing was modified — recalculate a fresh plan.",
        );
        onPlanApproved();
      } else if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Failed to approve recovery plan.");
      }
    } finally {
      setApproving(false);
    }
  }

  return (
    <section className="card">
      <div className="card-header">
        <div>
          <p className="eyebrow">Emergency Recovery</p>
          <h2>Report a Disruption</h2>
        </div>
        <span className="badge-date">For {selectedDate}</span>
      </div>

      <form className="form-stack" onSubmit={handlePropose}>
        <div className="field-row-3">
          <label className="field">
            <span>Resource</span>
            <select value={resource} onChange={(e) => setResource(e.target.value as Resource)}>
              <option value="OVEN">Oven</option>
              <option value="BAKER">Baker</option>
              <option value="RIDER">Rider</option>
            </select>
          </label>

          <label className="field">
            <span>Outage Start</span>
            <select value={startTime} onChange={(e) => setStartTime(e.target.value)}>
              {startOptions.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </label>

          <label className="field">
            <span>Outage End</span>
            <select value={endTime} onChange={(e) => setEndTime(e.target.value)}>
              {endOptions.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </label>
        </div>

        <button type="submit" className="btn btn-accent" disabled={planning}>
          {planning ? "Calculating recovery plan..." : "Preview Recovery Plan"}
        </button>
      </form>

      {error && (
        <div className="alert alert-error" role="alert">
          <span>{error}</span>
        </div>
      )}

      {staleWarning && (
        <div className="alert alert-warn" role="alert">
          <div>
            <strong>Stale plan (409)</strong>
            <p className="alert-detail">{staleWarning}</p>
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
        <div className="plan-box">
          <div className="plan-summary">
            <div>
              <strong>
                {plan.outage.resource} outage ({formatTimeIST(plan.outage.start)}–
                {formatTimeIST(plan.outage.end)})
              </strong>
              <p className="muted-note">
                {plan.changes.length} affected order{plan.changes.length === 1 ? "" : "s"} ·{" "}
                {plan.unaffected_order_ids.length} unaffected
              </p>
            </div>
            <span className={`pill pill-${plan.status.toLowerCase()}`}>{plan.status}</span>
          </div>

          {!plan.can_apply && (
            <div className="alert alert-error" role="alert">
              <div>
                <strong>Cannot apply atomically</strong>
                <p className="alert-detail">
                  {plan.can_apply_reason ??
                    "This plan exceeds DynamoDB's 100-item transaction limit and cannot be applied in one transaction."}
                </p>
              </div>
            </div>
          )}

          {plan.changes.length === 0 ? (
            <p className="muted-note">
              No existing orders are affected. Approving will block the free {plan.outage.resource.toLowerCase()}{" "}
              slots for this window.
            </p>
          ) : (
            <ul className="stack-list">
              {plan.changes.map((change) => {
                const product = productByOrder.get(change.order_id) ?? "cake";
                const customerMsg = buildCustomerRecoveryMessage(change, product, plan.outage.resource);
                return (
                  <li key={change.order_id} className="change-card">
                    <div className="order-item-top">
                      <strong>{formatProductName(product)}</strong>
                      <span className={`pill pill-${change.outcome.toLowerCase()}`}>
                        {change.outcome.replace("_", " ")}
                      </span>
                    </div>

                    <div className="before-after">
                      <div>
                        <span className="ba-label">Before</span>
                        <div>
                          Due {formatDateIST(change.promised_due)} {formatTimeIST(change.promised_due)}
                        </div>
                        <div className="tiny-hours">
                          Bake {formatTimeIST(change.old_schedule.bake.start)}–
                          {formatTimeIST(change.old_schedule.bake.end)}
                        </div>
                      </div>
                      <div className="ba-arrow" aria-hidden="true">
                        →
                      </div>
                      <div>
                        <span className="ba-label">After</span>
                        {change.new_due && change.new_schedule ? (
                          <>
                            <div>
                              Due {formatDateIST(change.new_due)} {formatTimeIST(change.new_due)}
                            </div>
                            <div className="tiny-hours">
                              Bake {formatTimeIST(change.new_schedule.bake.start)}–
                              {formatTimeIST(change.new_schedule.bake.end)}
                            </div>
                          </>
                        ) : (
                          <div className="unfulfillable-text">
                            Unfulfillable{change.reason ? ` (${reasonLabel(change.reason)})` : ""}
                          </div>
                        )}
                      </div>
                    </div>

                    <div className="message-box">
                      <p>{customerMsg}</p>
                      <CopyButton text={customerMsg} />
                    </div>
                  </li>
                );
              })}
            </ul>
          )}

          {plan.status === "Proposed" && (
            <button
              type="button"
              className="btn btn-primary"
              disabled={!plan.can_apply || approving}
              onClick={() => void handleApprove()}
            >
              {approving ? "Applying changes atomically..." : "Approve Recovery Plan"}
            </button>
          )}
        </div>
      )}
    </section>
  );
}
