import { useEffect, useMemo, useState, type FormEvent } from "react";
import { ApiError, createOrder, parseOrderMessage } from "../api";
import type {
  AlternativeSlot,
  OrderConflictResponse,
  OrderSuccessResponse,
  ParsedOrderResponse,
} from "../types";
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
  onDateChange: (newDate: string) => void;
  onOrderReserved: (dueDate: string) => void;
}

function snapDown15(hhmm: string): string {
  const [hStr, mStr] = hhmm.split(":");
  const h = Number(hStr);
  const m = Math.floor(Number(mStr) / 15) * 15;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

export function OrderFormPanel({
  selectedDate,
  passcode,
  onDateChange,
  onOrderReserved,
}: OrderFormPanelProps) {
  const timeOptions = useMemo(() => buildTimeOptions(9, 21).filter((t) => t >= "09:30"), []);

  const [messageText, setMessageText] = useState("");
  const [parsing, setParsing] = useState(false);
  const [parseError, setParseError] = useState<string | null>(null);
  const [parseResult, setParseResult] = useState<ParsedOrderResponse | null>(null);
  const [missingFields, setMissingFields] = useState<Set<string>>(() => new Set());
  const [timeHint, setTimeHint] = useState<string | null>(null);

  const [product, setProduct] = useState<string>(PRODUCTS[0].value);
  const [orderDate, setOrderDate] = useState<string>(selectedDate);
  const [dueTime, setDueTime] = useState<string>("18:00");
  const [customisation, setCustomisation] = useState("");
  const [idempotencyKey, setIdempotencyKey] = useState(() => crypto.randomUUID());

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<{ message: string; retryable: boolean } | null>(null);
  const [conflict, setConflict] = useState<OrderConflictResponse | null>(null);
  const [bookedOrder, setBookedOrder] = useState<OrderSuccessResponse | null>(null);

  useEffect(() => {
    setOrderDate(selectedDate);
    setConflict(null);
    setError(null);
    setMissingFields((prev) => {
      if (!prev.has("date")) return prev;
      const next = new Set(prev);
      next.delete("date");
      return next;
    });
  }, [selectedDate]);

  function clearMissing(field: string) {
    setMissingFields((prev) => {
      if (!prev.has(field)) return prev;
      const next = new Set(prev);
      next.delete(field);
      return next;
    });
    if (field === "time") {
      setTimeHint(null);
    }
  }

  async function handleParseMessage(event: FormEvent) {
    event.preventDefault();
    if (!passcode.trim()) {
      setParseError("Enter the demo passcode above before parsing a message.");
      return;
    }
    if (!messageText.trim()) {
      setParseError("Paste a customer message to parse.");
      return;
    }

    setParsing(true);
    setParseError(null);
    setConflict(null);
    setError(null);
    setBookedOrder(null);
    setTimeHint(null);

    try {
      const parsed = await parseOrderMessage(messageText, passcode);
      setParseResult(parsed);

      const nextMissing = new Set(parsed.missing);

      if (parsed.product && !nextMissing.has("product")) {
        setProduct(parsed.product);
      } else {
        setProduct("");
        nextMissing.add("product");
      }

      if (parsed.due) {
        const parsedDate = parsed.due.slice(0, 10);
        const rawHHMM = parsed.due.slice(11, 16);
        const snappedTime = snapDown15(rawHHMM);

        setOrderDate(parsedDate);
        if (parsedDate !== selectedDate) {
          onDateChange(parsedDate);
        }

        if (timeOptions.includes(snappedTime)) {
          setDueTime(snappedTime);
        } else {
          setDueTime("");
          nextMissing.add("time");
          setTimeHint(`Parsed time (${rawHHMM} IST) is outside delivery hours (09:30-21:00)`);
        }
      } else {
        if (nextMissing.has("date")) {
          setOrderDate("");
        }
        if (nextMissing.has("time")) {
          setDueTime("");
        }
      }

      setCustomisation(parsed.customisation ?? "");
      setMissingFields(nextMissing);
      setIdempotencyKey(crypto.randomUUID());
    } catch (err) {
      if (err instanceof ApiError) {
        setParseError(err.status === 401 ? "Incorrect demo passcode." : err.message);
      } else {
        setParseError("Could not parse message. Check your connection and try again.");
      }
    } finally {
      setParsing(false);
    }
  }

  async function submitReservation(targetDueIso: string, activeKey: string) {
    if (!passcode.trim()) {
      setError({ message: "Enter the demo passcode above before booking.", retryable: false });
      return;
    }
    if (!product || !orderDate || !dueTime) {
      const unfilled = new Set(missingFields);
      if (!product) unfilled.add("product");
      if (!orderDate) unfilled.add("date");
      if (!dueTime) unfilled.add("time");
      setMissingFields(unfilled);
      setError({ message: "Fill in the highlighted missing fields before reserving.", retryable: false });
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
        setMissingFields(new Set());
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
    if (!orderDate || !dueTime) {
      void submitReservation("", idempotencyKey);
      return;
    }
    const dueIso = buildIstIso(orderDate, dueTime);
    void submitReservation(dueIso, idempotencyKey);
  }

  function handleBookAlternative(nextSlot: AlternativeSlot) {
    const nextDate = nextSlot.due.slice(0, 10);
    const nextHHMM = nextSlot.due.slice(11, 16);
    setOrderDate(nextDate);
    clearMissing("date");
    if (timeOptions.includes(nextHHMM)) {
      setDueTime(nextHHMM);
      clearMissing("time");
    }
    void submitReservation(nextSlot.due, idempotencyKey);
  }

  function handleRetrySameRequest() {
    if (!orderDate || !dueTime) return;
    const dueIso = buildIstIso(orderDate, dueTime);
    void submitReservation(dueIso, idempotencyKey);
  }

  const productMissing = missingFields.has("product") || !product;
  const dateMissing = missingFields.has("date") || !orderDate;
  const timeMissing = missingFields.has("time") || !dueTime;
  const lowConfidence = parseResult !== null && parseResult.confidence < 0.7;

  return (
    <section className="card">
      <div className="parser-box">
        <div className="card-header">
          <div>
            <p className="eyebrow">English &amp; Hinglish Reader</p>
            <h2>Paste customer message</h2>
          </div>
          {parseResult && (
            <span className={`pill ${lowConfidence ? "pill-proposed" : "pill-confirmed"}`}>
              {Math.round(parseResult.confidence * 100)}% match
            </span>
          )}
        </div>

        <form className="form-stack" onSubmit={handleParseMessage}>
          <label className="field">
            <span>Customer text (WhatsApp / SMS)</span>
            <textarea
              rows={2}
              maxLength={500}
              placeholder='e.g. "kal shaam 6 baje chocolate cake, eggless"'
              value={messageText}
              onChange={(e) => setMessageText(e.target.value)}
            />
          </label>
          <button
            type="submit"
            className="btn btn-secondary"
            disabled={parsing || !messageText.trim()}
          >
            {parsing ? "Parsing message..." : "Parse Message"}
          </button>
        </form>

        {parseError && (
          <div className="alert alert-error" role="alert">
            <span>{parseError}</span>
          </div>
        )}

        {lowConfidence && parseResult && (
          <div className="alert alert-warn" role="status">
            <span>
              Low confidence ({Math.round(parseResult.confidence * 100)}%) — please review all
              fields carefully before pressing Reserve Slot.
            </span>
          </div>
        )}

        {missingFields.has("quantity") && (
          <div className="alert alert-warn" role="status">
            <span>
              Quantity unclear or more than 1 cake — BakeSlot reserves 1 cake per order. Confirm
              this is for 1 cake or submit separate bookings.
            </span>
          </div>
        )}
      </div>

      <hr className="section-divider" />

      <div className="card-header">
        <div>
          <p className="eyebrow">Promise Check &amp; Book</p>
          <h2>New Order</h2>
        </div>
        <span className="badge-date">{orderDate ? `For ${orderDate}` : "Date needed"}</span>
      </div>

      <form className="form-stack" onSubmit={handleSubmit}>
        <label className={`field ${missingFields.has("product") && !product ? "field-missing" : ""}`}>
          <span>Cake / Product</span>
          <select
            value={product}
            aria-invalid={productMissing}
            onChange={(e) => {
              setProduct(e.target.value);
              setBookedOrder(null);
              if (e.target.value) clearMissing("product");
            }}
          >
            <option value="">-- Select cake --</option>
            {PRODUCTS.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </select>
          {missingFields.has("product") && !product && (
            <span className="field-hint">Product missing or multiple cakes mentioned — pick one cake.</span>
          )}
        </label>

        <div className="field-row">
          <label className={`field ${missingFields.has("date") && !orderDate ? "field-missing" : ""}`}>
            <span>Delivery Date</span>
            <input
              type="date"
              value={orderDate}
              aria-invalid={dateMissing}
              onChange={(e) => {
                const val = e.target.value;
                setOrderDate(val);
                setBookedOrder(null);
                if (val) {
                  clearMissing("date");
                  onDateChange(val);
                }
              }}
            />
            {missingFields.has("date") && !orderDate && (
              <span className="field-hint">Date missing or unclear — pick the delivery date.</span>
            )}
          </label>

          <label className={`field ${missingFields.has("time") && !dueTime ? "field-missing" : ""}`}>
            <span>Delivery Time (IST)</span>
            <select
              value={dueTime}
              aria-invalid={timeMissing}
              onChange={(e) => {
                setDueTime(e.target.value);
                setBookedOrder(null);
                if (e.target.value) clearMissing("time");
              }}
            >
              <option value="">-- Select time --</option>
              {timeOptions.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
            {missingFields.has("time") && !dueTime && (
              <span className="field-hint">
                {timeHint ?? "Time missing or ambiguous (e.g. morning vs evening)."}
              </span>
            )}
          </label>
        </div>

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

        <button
          type="submit"
          className="btn btn-primary"
          disabled={submitting || !product || !orderDate || !dueTime}
        >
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
