import { ChevronDown, KeyRound } from "lucide-react";
import { useState } from "react";
import type { ScheduleOrder } from "../types";
import { formatProductName, formatTimeIST } from "../utils";

export const ORDER_THREAD_PALETTE = [
  "#2F6B4F",
  "#2F5F8A",
  "#7C4D6B",
  "#8A6024",
  "#2B6E75",
  "#8B433B",
  "#495C82",
] as const;

export function buildOrderColorMap(orders: ScheduleOrder[]): Map<string, string> {
  const sorted = [...orders].sort(
    (a, b) => a.due.localeCompare(b.due) || a.order_id.localeCompare(b.order_id),
  );
  const map = new Map<string, string>();
  sorted.forEach((order, idx) => {
    map.set(order.order_id, ORDER_THREAD_PALETTE[idx % ORDER_THREAD_PALETTE.length]);
  });
  return map;
}

function stepMinutes(startIso: string, endIso: string, fallback: number): number {
  const diff = (new Date(endIso).getTime() - new Date(startIso).getTime()) / 60000;
  return Number.isFinite(diff) && diff > 0 ? diff : fallback;
}

interface OrdersLedgerProps {
  date: string;
  orders: ScheduleOrder[];
  loading: boolean;
  error: string | null;
  isAuthError: boolean;
  hasPasscode: boolean;
  highlightedOrderId: string | null;
  onHighlightOrder: (orderId: string | null) => void;
  onRetry: () => void;
  onFocusPasscode: () => void;
}

export function OrdersLedger({
  date,
  orders,
  loading,
  error,
  isAuthError,
  hasPasscode,
  highlightedOrderId,
  onHighlightOrder,
  onRetry,
  onFocusPasscode,
}: OrdersLedgerProps) {
  const [expandedOrderIds, setExpandedOrderIds] = useState<Set<string>>(() => new Set());
  const colorMap = buildOrderColorMap(orders);

  function toggleOrderRow(orderId: string) {
    setExpandedOrderIds((prev) => {
      const next = new Set(prev);
      if (next.has(orderId)) next.delete(orderId);
      else next.add(orderId);
      return next;
    });
  }

  return (
    <section className="ledger-section" aria-labelledby="ledger-heading">
      <div className="ledger-head">
        <div>
          <p className="eyebrow">Promised Deliveries</p>
          <h2 id="ledger-heading" className="section-title">
            {orders.length > 0 ? `${orders.length} scheduled for ${date}` : `Kitchen ledger · ${date}`}
          </h2>
        </div>
      </div>

      {!hasPasscode ? (
        <div className="empty-state">
          <p className="empty-state-title">Ledger locked for preview</p>
          <p className="muted-note">
            Enter the demo passcode in the top bar to load promised cakes and inspect step timings.
          </p>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onFocusPasscode}>
            <KeyRound size={15} strokeWidth={1.5} aria-hidden="true" />
            <span>Enter passcode</span>
          </button>
        </div>
      ) : isAuthError ? (
        <div className="notice notice-warn" role="alert">
          <div className="notice-copy">
            <strong>That passcode didn’t match</strong>
            <span>
              Check the demo passcode in the top bar for typos—passcodes are never saved in your
              browser.
            </span>
          </div>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onFocusPasscode}>
            Try again
          </button>
        </div>
      ) : error ? (
        <div className="notice notice-err" role="alert">
          <div className="notice-copy">
            <strong>Could not load schedule</strong>
            <span>{error}</span>
          </div>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
            Retry
          </button>
        </div>
      ) : loading && orders.length === 0 ? (
        <div className="ledger-skeleton" aria-busy="true" aria-label="Loading promised deliveries">
          <div className="skeleton-line" />
          <div className="skeleton-line" />
          <div className="skeleton-line short" />
        </div>
      ) : orders.length === 0 ? (
        <div className="empty-state">
          <p className="empty-state-title">A quiet bench on {date}</p>
          <p className="muted-note">
            No cakes promised yet. Paste a WhatsApp customer message or pick a delivery time in
            Compose order to reserve the first slot.
          </p>
        </div>
      ) : (
        <ul className="orders-rows">
          {orders.map((order) => {
            const expanded = expandedOrderIds.has(order.order_id);
            const isHighlighted = highlightedOrderId === order.order_id;
            const threadColor = colorMap.get(order.order_id) ?? ORDER_THREAD_PALETTE[0];
            const prepMin = stepMinutes(order.schedule.prep.start, order.schedule.prep.end, 30);
            const bakeMin = stepMinutes(order.schedule.bake.start, order.schedule.bake.end, 45);
            const decMin = stepMinutes(
              order.schedule.decorate.start,
              order.schedule.decorate.end,
              45,
            );
            const rideMin = stepMinutes(order.schedule.ride.start, order.schedule.ride.end, 30);
            const isUnfulfillable = order.status.toLowerCase() === "unfulfillable";

            return (
              <li
                key={order.order_id}
                className={`order-row ${isHighlighted ? "order-row-active" : ""}`}
                onMouseEnter={() => onHighlightOrder(order.order_id)}
                onMouseLeave={() => onHighlightOrder(null)}
              >
                <button
                  type="button"
                  className="order-row-trigger"
                  aria-expanded={expanded}
                  onClick={() => toggleOrderRow(order.order_id)}
                >
                  <div className="order-row-main">
                    <div className="order-identity">
                      <span
                        className="order-thread-swatch"
                        style={{ backgroundColor: threadColor }}
                        aria-hidden="true"
                      />
                      <div>
                        <span className="order-product">{formatProductName(order.product)}</span>
                        {order.customisation && (
                          <span className="order-custom">{order.customisation}</span>
                        )}
                      </div>
                    </div>

                    <div className="order-row-meta">
                      <span className="status-dot-label">
                        <span
                          className={`status-dot ${isUnfulfillable ? "status-dot-unfulfillable" : ""}`}
                        />
                        {order.status}
                      </span>
                      <span className="order-due-lg tabular">{formatTimeIST(order.due)}</span>
                      <ChevronDown
                        size={16}
                        strokeWidth={1.5}
                        aria-hidden="true"
                        style={{
                          transform: expanded ? "rotate(180deg)" : "rotate(0deg)",
                          transition: "transform 160ms ease-out",
                        }}
                      />
                    </div>
                  </div>

                  <div className="segmented-bar" aria-hidden="true">
                    <span className="seg-prep" style={{ flex: prepMin }} />
                    <span className="seg-bake" style={{ flex: bakeMin }} />
                    <span className="seg-decorate" style={{ flex: decMin }} />
                    <span className="seg-ride" style={{ flex: rideMin }} />
                  </div>
                </button>

                {expanded && (
                  <div className="order-steps-detail">
                    {order.steps.map((s) => (
                      <div key={s.step} className="step-detail-item">
                        <span className="step-detail-name">{s.step}</span>
                        <span className="tabular">
                          {formatTimeIST(s.start)} – {formatTimeIST(s.end)}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
