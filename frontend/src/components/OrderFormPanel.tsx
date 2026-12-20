import { AlertCircle, CheckCircle2, ChevronDown, MessageSquareText } from "lucide-react";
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
  onOrderReserved: (dueDate: string, orderId: string) => void;
  onNotify: (message: string) => void;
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
  onNotify,
}: OrderFormPanelProps) {
  const timeOptions = useMemo(() => buildTimeOptions(9, 21).filter((t) => t >= "09:30"), []);

  const [readerOpen, setReaderOpen] = useState(true);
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
    if (field === "time") setTimeHint(null);
  }

  async function handleParseMessage(event: FormEvent) {
    event.preventDefault();
    if (!passcode.trim()) {
      setParseError("Enter the demo passcode in the top bar before parsing.");
      return;
    }
    if (!messageText.trim()) {
      setParseError("Paste a customer message to read.");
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
        if (nextMissing.has("date")) setOrderDate("");
        if (nextMissing.has("time")) setDueTime("");
      }

      setCustomisation(parsed.customisation ?? "");
      setMissingFields(nextMissing);
      setIdempotencyKey(crypto.randomUUID());
    } catch (err) {
      if (err instanceof ApiError) {
        setParseError(
          err.status === 401
            ? "That demo passcode didn’t match — check the passcode box above and try again."
            : err.message,
        );
      } else {
        setParseError("Could not parse message. Check your connection and try again.");
      }
    } finally {
      setParsing(false);
    }
  }

  async function submitReservation(targetDueIso: string, activeKey: string) {
    if (!passcode.trim()) {
      setError({ message: "Enter the demo passcode in the top bar before reserving.", retryable: false });
      return;
    }
    if (!product || !orderDate || !dueTime) {
      const unfilled = new Set(missingFields);
      if (!product) unfilled.add("product");
      if (!orderDate) unfilled.add("date");
      if (!dueTime) unfilled.add("time");
      setMissingFields(unfilled);
      setError({ message: "Complete the highlighted fields before reserving.", retryable: false });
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
        onOrderReserved(result.order.due.slice(0, 10), result.order.order_id);
        onNotify(
          `Reserved ${formatProductName(result.order.product)} for ${formatTimeIST(result.order.due)}`,
        );
      } else {
        setBookedOrder(null);
        setConflict(result.conflict);
      }
    } catch (err) {
      if (err instanceof ApiError) {
        const retryable = err.status === 429 || err.status === 503 || err.status === 0;
        if (err.status === 422) setIdempotencyKey(crypto.randomUUID());
        setError({
          message:
            err.status === 401
              ? "That demo passcode didn’t match — check the passcode box above and try again."
              : err.message,
          retryable,
        });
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
    void submitReservation(buildIstIso(orderDate, dueTime), idempotencyKey);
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
    void submitReservation(buildIstIso(orderDate, dueTime), idempotencyKey);
  }

  const productMissing = missingFields.has("product") || !product;
  const dateMissing = missingFields.has("date") || !orderDate;
  const timeMissing = missingFields.has("time") || !dueTime;
  const lowConfidence = parseResult !== null && parseResult.confidence < 0.7;

  return (
    <section className="panel-card" aria-labelledby="compose-heading">
      <div className="panel-head">
        <div>
          <p className="eyebrow">Order Desk</p>
          <h2 id="compose-heading" className="panel-title">
            Compose order
          </h2>
        </div>
        {parseResult && (
          <span className={`meta-pill ${lowConfidence ? "meta-pill-warn" : "meta-pill-ok"}`}>
            {Math.round(parseResult.confidence * 100)}% parse match
          </span>
        )}
      </div>

      {/* Step 1: Paste message (collapsible) */}
      <div className="step-section">
        <button
          type="button"
          className="step-header-btn"
          aria-expanded={readerOpen}
          onClick={() => setReaderOpen((prev) => !prev)}
        >
          <span className="step-label-row">
            <span className="step-num">1</span>
            <span>Paste customer message</span>
          </span>
          <ChevronDown
            size={16}
            strokeWidth={1.5}
            aria-hidden="true"
            style={{
              transform: readerOpen ? "rotate(180deg)" : "rotate(0deg)",
              transition: "transform 160ms ease-out",
            }}
          />
        </button>

        {readerOpen && (
          <form className="form-stack" onSubmit={handleParseMessage}>
            <label className="field">
              <span className="field-label">WhatsApp or SMS text (English / Hinglish)</span>
              <textarea
                rows={2}
                maxLength={500}
                placeholder='kal shaam 6 baje chocolate cake, eggless'
                value={messageText}
                onChange={(e) => setMessageText(e.target.value)}
              />
            </label>
            <button
              type="submit"
              className="btn btn-secondary"
              disabled={parsing || !messageText.trim()}
            >
              <MessageSquareText size={16} strokeWidth={1.5} aria-hidden="true" />
              <span>{parsing ? "Reading message..." : "Parse message"}</span>
            </button>
          </form>
        )}

        {parseError && (
          <div className="notice notice-err" role="alert">
            <span>{parseError}</span>
          </div>
        )}

        {lowConfidence && parseResult && (
          <div className="notice notice-warn" role="status">
            <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
            <div className="notice-copy">
              <strong>Low confidence ({Math.round(parseResult.confidence * 100)}%)</strong>
              <span>Review every field below before pressing Reserve Slot.</span>
            </div>
          </div>
        )}

        {missingFields.has("quantity") && (
          <div className="notice notice-warn" role="status">
            <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
            <div className="notice-copy">
              <strong>One cake per order</strong>
              <span>Confirm this booking is for 1 cake or place separate reservations.</span>
            </div>
          </div>
        )}
      </div>

      <hr className="hairline-rule" />

      {/* Step 2 & 3: Review details & Reserve */}
      <form className="form-stack" onSubmit={handleSubmit}>
        <div className="step-label-row">
          <span className="step-num">2</span>
          <span>Review details</span>
        </div>

        <label className={`field ${missingFields.has("product") && !product ? "field-missing" : ""}`}>
          <span className="field-label">Product</span>
          <select
            value={product}
            aria-invalid={productMissing}
            onChange={(e) => {
              setProduct(e.target.value);
              setBookedOrder(null);
              if (e.target.value) clearMissing("product");
            }}
          >
            <option value="">Select cake flavour</option>
            {PRODUCTS.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </select>
          {missingFields.has("product") && !product && (
            <span className="field-hint">Product missing or multiple cakes mentioned — select one.</span>
          )}
        </label>

        <div className="field-grid-2">
          <label className={`field ${missingFields.has("date") && !orderDate ? "field-missing" : ""}`}>
            <span className="field-label">Delivery date</span>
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
              <span className="field-hint">Date unclear — choose delivery date.</span>
            )}
          </label>

          <label className={`field ${missingFields.has("time") && !dueTime ? "field-missing" : ""}`}>
            <span className="field-label">Delivery time (IST)</span>
            <select
              value={dueTime}
              aria-invalid={timeMissing}
              onChange={(e) => {
                setDueTime(e.target.value);
                setBookedOrder(null);
                if (e.target.value) clearMissing("time");
              }}
            >
              <option value="">Select slot</option>
              {timeOptions.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
            {missingFields.has("time") && !dueTime && (
              <span className="field-hint">
                {timeHint ?? "Time missing or ambiguous (morning vs evening)."}
              </span>
            )}
          </label>
        </div>

        <label className="field">
          <span className="field-label">Customisation (optional)</span>
          <input
            type="text"
            maxLength={200}
            placeholder="Eggless, Happy Birthday"
            value={customisation}
            onChange={(e) => {
              setCustomisation(e.target.value);
              setBookedOrder(null);
            }}
          />
        </label>

        <hr className="hairline-rule" />

        <div className="step-label-row">
          <span className="step-num">3</span>
          <span>Reserve</span>
        </div>

        <button
          type="submit"
          className="btn btn-primary"
          disabled={submitting || !product || !orderDate || !dueTime}
        >
          {submitting ? "Checking capacity..." : "Reserve Slot"}
        </button>
      </form>

      {error && (
        <div className="notice notice-err" role="alert">
          <div className="notice-copy">
            <strong>Booking failed</strong>
            <span>{error.message}</span>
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
        <div className="notice notice-info" role="status">
          <div className="notice-copy">
            <strong>Slot unavailable</strong>
            <span>{reasonLabel(conflict.reason)}</span>
            {conflict.next_slot ? (
              <span>
                Next free slot:{" "}
                <strong className="tabular">
                  {formatDateIST(conflict.next_slot.due)} at {formatTimeIST(conflict.next_slot.due)}
                </strong>
              </span>
            ) : (
              <span>No free slot available today or tomorrow.</span>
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
        <div className="notice notice-ok" role="status">
          <CheckCircle2 size={18} strokeWidth={1.5} className="animated-check" aria-hidden="true" />
          <div className="notice-copy">
            <strong>
              Confirmed {formatProductName(bookedOrder.product)} · {formatDateIST(bookedOrder.due)} at{" "}
              <span className="tabular">{formatTimeIST(bookedOrder.due)}</span>
            </strong>
            {bookedOrder.idempotent_replay && (
              <span className="meta-pill meta-pill-ok">Idempotent replay</span>
            )}
              <div className="quote-copy-row">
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
                  onCopied={() => onNotify("Customer confirmation copied")}
                />
              </div>
          </div>
        </div>
      )}
    </section>
  );
}
