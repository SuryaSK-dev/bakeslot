import { useEffect, useMemo, useState, type FormEvent } from "react";
import { ApiError, createOrder } from "../api";
import type { AlternativeSlot, OrderConflictResponse, OrderSuccessResponse } from "../types";
import {
  PRODUCTS,
  buildIstIso,
  buildOrderConfirmationMessage,
  buildTimeOptions,
  formatDateIST,
  formatProductName,
  formatTimeIST,
  reasonLabel,
} from "../utils";
import { CopyButton } from "./CopyButton";

interface OrderFormPanelProps {
  selectedDate: string;
  passcode: string;
  onOrderReserved: (dueDate: string) => void;
}

export function OrderFormPanel({ selectedDate, passcode, onOrderReserved }: OrderFormPanelProps) {
  const timeOptions = useMemo(() => buildTimeOptions(9, 21).filter((t) => t >= "09:30"), []);
  const [product, setProduct] = useState<string>(PRODUCTS[0].value);
  const [customisation, setCustomisation] = useState("");
  const [dueTime, setDueTime] = useState("18:00");
  const [idempotencyKey, setIdempotencyKey] = useState(() => crypto.randomUUID());

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<{ message: string; retryable: boolean } | null>(null);
  const [conflict, setConflict] = useState<OrderConflictResponse | null>(null);
  const [bookedOrder, setBookedOrder] = useState<OrderSuccessResponse | null>(null);

  useEffect(() => {
    setConflict(null);
    setError(null);
  }, [selectedDate]);

  async function submitReservation(targetDueIso: string, activeKey: string) {
    if (!passcode.trim()) {
      setError({ message: "Enter the demo passcode above before booking.", retryable: false });
      return;
    }

    setSubmitting(true);
    setError(null);
    setConflict(null);

    try {
      const result = await createOrder(
        {
          product,
          due: targetDueIso,
          customisation,
          idempotencyKey: activeKey,
        },
        passcode,
      );

      if (result.kind === "reserved") {
        setBookedOrder(result.order);
        setConflict(null);
        // Generate a fresh key only after a confirmed booking so the next new order is distinct.
        setIdempotencyKey(crypto.randomUUID());
        onOrderReserved(result.order.due.slice(0, 10));
      } else {
        setBookedOrder(null);
        setConflict(result.conflict);
      }
    } catch (err) {
      if (err instanceof ApiError) {
        const retryable = err.status === 503 || err.status === 0;
        if (err.status === 422) {
          // Payload diverged from an already-completed key; reset key for subsequent edits.
          setIdempotencyKey(crypto.randomUUID());
        }
        setError({ message: err.message, retryable });
      } else {
        setError({ message: "Unexpected error while reserving order.", retryable: true });
      }
    } finally {
      setSubmitting(false);
    }
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const dueIso = buildIstIso(selectedDate, dueTime);
    void submitReservation(dueIso, idempotencyKey);
  }

  function handleBookAlternative(nextSlot: AlternativeSlot) {
    // Keep the exact same Idempotency-Key when retrying with the suggested next slot.
    const nextDate = nextSlot.due.slice(0, 10);
    const nextHHMM = nextSlot.due.slice(11, 16);
    if (nextDate === selectedDate && timeOptions.includes(nextHHMM)) {
      setDueTime(nextHHMM);
    }
    void submitReservation(nextSlot.due, idempotencyKey);
  }

  function handleRetrySameRequest() {
    // Keep the exact same Idempotency-Key on retry.
    const dueIso = buildIstIso(selectedDate, dueTime);
    void submitReservation(dueIso, idempotencyKey);
  }

  return (
    <section className="card">
      <div className="card-header">
        <div>
          <p className="eyebrow">Promise Check &amp; Book</p>
          <h2>New Order</h2>
        </div>
        <span className="badge-date">For {selectedDate}</span>
      </div>

      <form className="form-stack" onSubmit={handleSubmit}>
        <label className="field">
          <span>Cake / Product</span>
          <select
            value={product}
            onChange={(e) => {
              setProduct(e.target.value);
              setBookedOrder(null);
            }}
          >
            {PRODUCTS.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </select>
        </label>

        <div className="field-row">
          <label className="field">
            <span>Delivery Time (IST)</span>
            <select
              value={dueTime}
              onChange={(e) => {
                setDueTime(e.target.value);
                setBookedOrder(null);
              }}
            >
              {timeOptions.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </label>

          <label className="field">
            <span>Customisation (optional)</span>
            <input
              type="text"
              maxLength={200}
              placeholder="e.g. Eggless, Happy Birthday"
              value={customisation}
              onChange={(e) => {
                setCustomisation(e.target.value);
                setBookedOrder(null);
              }}
            />
          </label>
        </div>

        <button type="submit" className="btn btn-primary" disabled={submitting}>
          {submitting ? "Checking kitchen & reserving..." : "Reserve Slot"}
        </button>
      </form>

      {error && (
        <div className="alert alert-error" role="alert">
          <div>
            <strong>Booking failed:</strong> {error.message}
          </div>
          {error.retryable && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={handleRetrySameRequest}
              disabled={submitting}
            >
              Retry
            </button>
          )}
        </div>
      )}

      {conflict && (
        <div className="alert alert-warn" role="status">
          <div>
            <strong>Slot unavailable</strong>
            <p className="alert-detail">{reasonLabel(conflict.reason)}</p>
            {conflict.next_slot ? (
              <p className="alert-detail">
                Next free slot:{" "}
                <strong>
                  {formatDateIST(conflict.next_slot.due)} at {formatTimeIST(conflict.next_slot.due)}
                </strong>
              </p>
            ) : (
              <p className="alert-detail">No free slot available today or tomorrow.</p>
            )}
          </div>
          {conflict.next_slot && (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={submitting}
              onClick={() => handleBookAlternative(conflict.next_slot!)}
            >
              Book this time
            </button>
          )}
        </div>
      )}

      {bookedOrder && (
        <div className="alert alert-success" role="status">
          <div className="success-block">
            <div className="success-head">
              <strong>
                Booked {formatProductName(bookedOrder.product)} for {formatDateIST(bookedOrder.due)} at{" "}
                {formatTimeIST(bookedOrder.due)}
              </strong>
              {bookedOrder.idempotent_replay && <span className="pill pill-confirmed">Idempotent replay</span>}
            </div>
            <div className="message-box">
              <p>
                {buildOrderConfirmationMessage(
                  bookedOrder.product,
                  bookedOrder.due,
                  bookedOrder.customisation,
                )}
              </p>
              <CopyButton
                text={buildOrderConfirmationMessage(
                  bookedOrder.product,
                  bookedOrder.due,
                  bookedOrder.customisation,
                )}
              />
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
