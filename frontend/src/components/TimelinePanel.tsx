import type { Resource, ScheduleOrder, ScheduleResponse, ScheduleSlot } from "../types";
import { formatProductName, formatTimeIST } from "../utils";

interface TimelinePanelProps {
  date: string;
  schedule: ScheduleResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

const RESOURCES: Array<{ key: Resource; label: string; hours: string; offDutyUntilSlot: number }> = [
  { key: "BAKER", label: "Baker", hours: "06:00-21:00", offDutyUntilSlot: 0 },
  { key: "OVEN", label: "Oven", hours: "06:00-21:00", offDutyUntilSlot: 0 },
  { key: "RIDER", label: "Rider", hours: "09:00-21:00", offDutyUntilSlot: 12 },
];

const TOTAL_SLOTS = 60; // 06:00 to 21:00 in 15-min increments
const HOUR_MARKS = [6, 8, 10, 12, 14, 16, 18, 20];

function slotIndexFromHHMM(hhmm: string): number {
  const hour = Number(hhmm.slice(0, 2));
  const minute = Number(hhmm.slice(2, 4));
  return (hour - 6) * 4 + Math.floor(minute / 15);
}

function buildOrderProductLookup(orders: ScheduleOrder[]): Map<string, string> {
  const map = new Map<string, string>();
  for (const order of orders) {
    map.set(order.order_id, formatProductName(order.product));
  }
  return map;
}

export function TimelinePanel({ date, schedule, loading, error, onRetry }: TimelinePanelProps) {
  const orders = schedule?.orders ?? [];
  const slots = schedule?.slots ?? [];
  const productByOrder = buildOrderProductLookup(orders);

  const slotMap = new Map<string, ScheduleSlot>();
  for (const slot of slots) {
    slotMap.set(`${slot.resource}:${slot.time}`, slot);
  }

  return (
    <section className="card">
      <div className="card-header">
        <div>
          <p className="eyebrow">Day Timeline</p>
          <h2>{date} Kitchen Schedule</h2>
        </div>
        <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry} disabled={loading}>
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {error && (
        <div className="alert alert-error" role="alert">
          <span>{error}</span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
            Retry
          </button>
        </div>
      )}

      {loading && !schedule && <p className="muted-note">Loading schedule for {date}...</p>}

      <div className="timeline-scroll" aria-label="Resource timeline from 06:00 to 21:00">
        <div className="timeline-grid">
          <div className="timeline-axis">
            <div className="timeline-label-col" />
            <div className="timeline-hours">
              {HOUR_MARKS.map((h) => (
                <span
                  key={h}
                  className="hour-mark"
                  style={{ left: `${(((h - 6) * 4) / TOTAL_SLOTS) * 100}%` }}
                >
                  {String(h).padStart(2, "0")}:00
                </span>
              ))}
            </div>
          </div>

          {RESOURCES.map((res) => {
            const cells = Array.from({ length: TOTAL_SLOTS }, (_, idx) => {
              const totalMinutes = 6 * 60 + idx * 15;
              const hh = String(Math.floor(totalMinutes / 60)).padStart(2, "0");
              const mm = String(totalMinutes % 60).padStart(2, "0");
              const hhmm = `${hh}${mm}`;
              const occupied = slotMap.get(`${res.key}:${hhmm}`);
              const offDuty = idx < res.offDutyUntilSlot;

              let cellClass = "slot-cell slot-free";
              let title = `${res.label} ${hh}:${mm} — Free`;

              if (offDuty) {
                cellClass = "slot-cell slot-off";
                title = `${res.label} ${hh}:${mm} — Off duty`;
              } else if (occupied) {
                if (occupied.kind === "outage") {
                  cellClass = "slot-cell slot-outage";
                  title = `${res.label} ${hh}:${mm} — Outage`;
                } else {
                  cellClass = `slot-cell slot-step-${occupied.step || "order"}`;
                  const productLabel = productByOrder.get(occupied.owner) ?? "Order";
                  title = `${res.label} ${hh}:${mm} — ${productLabel} (${occupied.step})`;
                }
              }

              return <div key={hhmm} className={cellClass} title={title} data-slot-idx={slotIndexFromHHMM(hhmm)} />;
            });

            return (
              <div key={res.key} className="timeline-row">
                <div className="timeline-label-col">
                  <strong>{res.label}</strong>
                  <span className="tiny-hours">{res.hours}</span>
                </div>
                <div className="timeline-track">{cells}</div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="legend">
        <span className="legend-item"><i className="swatch slot-step-prep" />Prep</span>
        <span className="legend-item"><i className="swatch slot-step-bake" />Bake</span>
        <span className="legend-item"><i className="swatch slot-step-decorate" />Decorate</span>
        <span className="legend-item"><i className="swatch slot-step-ride" />Ride</span>
        <span className="legend-item"><i className="swatch slot-outage" />Outage</span>
      </div>

      <div className="orders-list">
        <h3>Orders on {date} ({orders.length})</h3>
        {orders.length === 0 ? (
          <p className="muted-note">No orders booked for this date yet.</p>
        ) : (
          <ul className="stack-list">
            {orders.map((order) => (
              <li key={order.order_id} className="order-item">
                <div className="order-item-top">
                  <div>
                    <strong>{formatProductName(order.product)}</strong>
                    {order.customisation && <span className="custom-note"> — {order.customisation}</span>}
                  </div>
                  <span className={`pill pill-${order.status.toLowerCase()}`}>{order.status}</span>
                </div>
                <div className="order-due">Due {formatTimeIST(order.due)}</div>
                <div className="step-chips">
                  {order.steps.map((s) => (
                    <span key={s.step} className="step-chip">
                      {s.step}: {formatTimeIST(s.start)}–{formatTimeIST(s.end)}
                    </span>
                  ))}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
