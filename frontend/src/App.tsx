import { Festive, InstallHint } from "./Festive";
import { Calendar, CheckCircle2, Eye, EyeOff, KeyRound, Workflow } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, fetchSchedule } from "./api";
import { BakeSlotMark } from "./components/BakeSlotMark";
import { DisruptionPanel } from "./components/DisruptionPanel";
import { HowItWorksDrawer } from "./components/HowItWorksDrawer";
import { OrderFormPanel } from "./components/OrderFormPanel";
import { OrdersLedger } from "./components/OrdersLedger";
import { TimelinePanel } from "./components/TimelinePanel";
import type { DisruptionPlan, ScheduleResponse } from "./types";
import { formatDateIST, formatTimeIST, getTomorrowDateIST } from "./utils";

function formatShortIsoDateLabel(dateStr: string): string {
  return formatDateIST(`${dateStr}T12:00:00+05:30`);
}

function getTodayDateIST(): string {
  const ist = new Date(Date.now() + 330 * 60 * 1000);
  const y = ist.getUTCFullYear();
  const m = String(ist.getUTCMonth() + 1).padStart(2, "0");
  const d = String(ist.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function App({passcode, setPasscode, initialDate, backLabel, onBack}: {
  passcode: string; setPasscode: (value:string)=>void; initialDate:string; backLabel:string; onBack:()=>void;
}) {
  const [showPasscode, setShowPasscode] = useState(false);
  const [selectedDate, setSelectedDate] = useState<string>(() => initialDate || getTomorrowDateIST());

  const [schedule, setSchedule] = useState<ScheduleResponse | null>(null);
  const [loadingSchedule, setLoadingSchedule] = useState(false);
  const [scheduleError, setScheduleError] = useState<string | null>(null);
  const [isAuthError, setIsAuthError] = useState(false);
  const [loadEpoch, setLoadEpoch] = useState(0);

  const [recentlyBookedOrderId, setRecentlyBookedOrderId] = useState<string | null>(null);
  const [disruptionPreview, setDisruptionPreview] = useState<DisruptionPlan | null>(null);
  const [settledOrderIds, setSettledOrderIds] = useState<Set<string>>(() => new Set());
  const [highlightedOrderId, setHighlightedOrderId] = useState<string | null>(null);

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [toastMessage, setToastMessage] = useState<string | null>(null);

  const toastTimerRef = useRef<number | null>(null);
  const bookedTimerRef = useRef<number | null>(null);
  const settledTimerRef = useRef<number | null>(null);
  const passcodeInputRef = useRef<HTMLInputElement | null>(null);

  const showToast = useCallback((message: string) => {
    setToastMessage(message);
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current);
    }
    toastTimerRef.current = window.setTimeout(() => {
      setToastMessage(null);
    }, 3200);
  }, []);

  const focusPasscodeInput = useCallback(() => {
    passcodeInputRef.current?.focus();
    passcodeInputRef.current?.select();
  }, []);

  const requestId = useRef(0);
  const [offline, setOffline] = useState(!navigator.onLine);
  const loadSchedule = useCallback(async () => {
    const id = ++requestId.current;
    if (!passcode.trim()) {
      setSchedule(null);
      setScheduleError(null);
      setIsAuthError(false);
      return;
    }

    setLoadingSchedule(true);
    setScheduleError(null);
    setIsAuthError(false);
    try {
      const data = await fetchSchedule(selectedDate, passcode);
      if (requestId.current !== id) return;
      setSchedule(data);
      setLoadEpoch((prev) => prev + 1);
    } catch (err) {
      if (requestId.current !== id) return;
      setSchedule(null);
      if (err instanceof ApiError && err.status === 401) {
        setSchedule(null);
        setIsAuthError(true);
        setScheduleError("That demo passcode didn’t match the kitchen ledger.");
      } else if (err instanceof ApiError) {
        setScheduleError(err.message);
      } else {
        setScheduleError("Unable to reach the BakeSlot schedule API.");
      }
    } finally {
      if (requestId.current === id) setLoadingSchedule(false);
    }
  }, [passcode, selectedDate]);

  useEffect(() => {
    function update() {
      setOffline(!navigator.onLine);
      if (navigator.onLine) void loadSchedule();
    }
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, [loadSchedule]);

  useEffect(() => {
    requestId.current++;
    setSchedule(null);
    setLoadingSchedule(Boolean(passcode.trim()));
    setScheduleError(null);
    setIsAuthError(false);
    if (!passcode.trim()) {
      setSchedule(null);
      setScheduleError(null);
      setIsAuthError(false);
      return;
    }
    const timer = window.setTimeout(() => {
      void loadSchedule();
    }, 250);
    return () => window.clearTimeout(timer);
  }, [passcode, selectedDate, loadSchedule]);

  function handleOrderReserved(dueDate: string, orderId: string) {
    setRecentlyBookedOrderId(orderId);
    if (bookedTimerRef.current !== null) {
      window.clearTimeout(bookedTimerRef.current);
    }
    bookedTimerRef.current = window.setTimeout(() => {
      setRecentlyBookedOrderId(null);
    }, 1800);

    if (dueDate && dueDate !== selectedDate) {
      setSelectedDate(dueDate);
    } else {
      void loadSchedule();
    }
  }

  function handleDisruptionApproved(approvedPlan: DisruptionPlan) {
    const affected = new Set(approvedPlan.changes.map((c) => c.order_id));
    setSettledOrderIds(affected);
    if (settledTimerRef.current !== null) {
      window.clearTimeout(settledTimerRef.current);
    }
    settledTimerRef.current = window.setTimeout(() => {
      setSettledOrderIds(new Set());
    }, 1400);
    void loadSchedule();
  }

  const summarySentence = useMemo(() => {
    const dayText = selectedDate === getTodayDateIST() ? "today" : `on ${formatShortIsoDateLabel(selectedDate)}`;

    if (!passcode.trim()) {
      return {
        headline: "Promise only what the kitchen can keep.",
        lead: `Explore a Christmas Eve rush below, or enter the demo passcode to see bookings ${dayText}.`,
        isLoading: false,
      };
    }

    if (isAuthError) {
      return {
        headline: "The kitchen ledger didn’t recognise that passcode.",
        lead: "Double-check for a typo in the top bar—your passcode is kept in memory only.",
        isLoading: false,
      };
    }

    if (loadingSchedule && !schedule) {
      return {
        headline: "Reading today’s kitchen ledger…",
        lead: `Fetching confirmed promises and slot occupancy ${dayText}.`,
        isLoading: true,
      };
    }

    if (scheduleError && !schedule) {
      return {
        headline: "Could not load the kitchen ledger right now.",
        lead: scheduleError,
        isLoading: false,
      };
    }

    const orders = schedule?.orders ?? [];
    const confirmed = orders
      .filter((o) => o.status === "Confirmed")
      .sort((a, b) => a.due.localeCompare(b.due));
    const unfulfillableCount = orders.filter((o) => o.status === "Unfulfillable").length;

    if (confirmed.length === 0) {
      return {
        headline: `No confirmed deliveries ${dayText} yet — the bench is open.`,
        lead:
          unfulfillableCount > 0
            ? `${unfulfillableCount} unfulfillable order on record. Reserve a slot from the compose panel.`
            : "First delivery window starts at 9:30 am IST.",
        isLoading: false,
      };
    }

    const noun = confirmed.length === 1 ? "delivery" : "deliveries";
    const nextTime = formatTimeIST(confirmed[0].due);
    return {
      headline: `${confirmed.length} confirmed ${noun} ${dayText}. First due ${nextTime}.`,
      lead:
        unfulfillableCount > 0
          ? `Promise only what the kitchen can keep · ${unfulfillableCount} unfulfillable order flagged below.`
          : "Promise only what the kitchen can keep — one baker, one oven, one rider in 15-minute slots.",
      isLoading: false,
    };
  }, [passcode, isAuthError, loadingSchedule, schedule, scheduleError, selectedDate]);

  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand-left">
            <button className="btn-link" onClick={onBack}>← {backLabel}</button>
            <div className="wordmark-group">
              <BakeSlotMark size={30} />
              <span className="wordmark">BakeSlot</span>
            </div>
            <button
              type="button"
              className="btn-link"
              onClick={() => setDrawerOpen(true)}
            >
              <Workflow size={15} strokeWidth={1.5} aria-hidden="true" />
              <span>How it works</span>
            </button>
          </div>

          <div className="topbar-controls">
            <label className="topbar-control">
              <Calendar size={16} strokeWidth={1.5} className="topbar-icon" aria-hidden="true" />
              <input
                type="date"
                aria-label="Kitchen date"
                value={selectedDate}
                onChange={(e) => e.target.value && setSelectedDate(e.target.value)}
              />
            </label>

            <div style={import.meta.env.VITE_COGNITO_CLIENT || import.meta.env.MODE==="guest"?{display:"none"}:undefined} className={`topbar-control ${isAuthError ? "topbar-control-warn" : ""}`}>
              <KeyRound size={16} strokeWidth={1.5} className="topbar-icon" aria-hidden="true" />
              <input
                ref={passcodeInputRef}
                type={showPasscode ? "text" : "password"}
                aria-label="Demo passcode"
                readOnly={import.meta.env.MODE === "emulator"}
                placeholder="Passcode"
                autoComplete="off"
                value={import.meta.env.VITE_COGNITO_CLIENT?"":passcode}
                onChange={(e) => setPasscode(e.target.value)}
              />
              <button
                type="button"
                className="icon-toggle"
                aria-label={showPasscode ? "Hide passcode" : "Show passcode"}
                onClick={() => setShowPasscode((prev) => !prev)}
              >
                {showPasscode ? (
                  <EyeOff size={16} strokeWidth={1.5} aria-hidden="true" />
                ) : (
                  <Eye size={16} strokeWidth={1.5} aria-hidden="true" />
                )}
              </button>
            </div>
          </div>
        </div>
      </header>

      <div className="page-shell">
        <section className="hero-section" aria-labelledby="hero-heading">
          <span className="eyebrow">Asia/Kolkata · 15-minute slots</span>
          {summarySentence.isLoading ? (
            <div className="hero-skeleton" aria-busy="true">
              <div className="skeleton-hero" />
            </div>
          ) : (
            <h1 id="hero-heading" className="hero-title tabular">
              {summarySentence.headline}
            </h1>
          )}
          <p className="hero-subtitle">{summarySentence.lead}</p>
        </section>

        {offline && <div className="notice notice-warn" role="status">Offline. The board may be out of date. Reconnect before booking or approving changes.</div>}
        {!passcode.trim() && <Festive />}
        <InstallHint />
        <TimelinePanel
          date={selectedDate}
          schedule={schedule}
          loading={loadingSchedule}
          hasPasscode={Boolean(passcode.trim())}
          isAuthError={isAuthError}
          loadEpoch={loadEpoch}
          recentlyBookedOrderId={recentlyBookedOrderId}
          disruptionPreview={disruptionPreview}
          settledOrderIds={settledOrderIds}
          highlightedOrderId={highlightedOrderId}
          onHighlightOrder={setHighlightedOrderId}
          onRetry={() => void loadSchedule()}
        />

        <main className="editorial-grid">
          <div className="col-primary">
            <OrdersLedger
              date={selectedDate}
              orders={schedule?.orders ?? []}
              loading={loadingSchedule}
              error={scheduleError}
              isAuthError={isAuthError}
              hasPasscode={Boolean(passcode.trim())}
              highlightedOrderId={highlightedOrderId}
              onHighlightOrder={setHighlightedOrderId}
              onRetry={() => void loadSchedule()}
              onFocusPasscode={focusPasscodeInput}
            />
          </div>

          <aside className="col-rail" aria-label="Order and disruption controls">
            <OrderFormPanel
              selectedDate={selectedDate}
              passcode={passcode}
              onDateChange={setSelectedDate}
              onOrderReserved={handleOrderReserved}
              onNotify={showToast}
            />
            <DisruptionPanel
              key={selectedDate}
              selectedDate={selectedDate}
              passcode={passcode}
              orders={schedule?.orders ?? []}
              onPreviewChange={setDisruptionPreview}
              onPlanApproved={handleDisruptionApproved}
              onNotify={showToast}
            />
          </aside>
        </main>

        <footer className="site-footer">
          <div className="footer-brand">
            <BakeSlotMark size={20} />
            <span>BakeSlot · Built on AWS (Amplify, API Gateway, Lambda, DynamoDB)</span>
          </div>
          <div className="footer-links">
            <button type="button" className="btn-link" onClick={() => setDrawerOpen(true)}>
              How it works
            </button>
            <a
              href="https://github.com/SuryaSK-dev/bakeslot"
              target="_blank"
              rel="noreferrer"
              className="footer-link"
            >
              GitHub ↗
            </a>
          </div>
        </footer>
      </div>

      <HowItWorksDrawer open={drawerOpen} onClose={() => setDrawerOpen(false)} />

      {toastMessage && (
        <div className="toast-container" role="status" aria-live="polite">
          <div className="toast">
            <CheckCircle2 size={16} strokeWidth={1.5} aria-hidden="true" />
            <span>{toastMessage}</span>
          </div>
        </div>
      )}
    </>
  );
}

export default App;
