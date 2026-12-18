import { useCallback, useEffect, useState } from "react";
import { ApiError, fetchSchedule } from "./api";
import { DisruptionPanel } from "./components/DisruptionPanel";
import { OrderFormPanel } from "./components/OrderFormPanel";
import { TimelinePanel } from "./components/TimelinePanel";
import type { ScheduleResponse } from "./types";
import { getTomorrowDateIST } from "./utils";

export function App() {
  const [passcode, setPasscode] = useState("");
  const [showPasscode, setShowPasscode] = useState(false);
  const [selectedDate, setSelectedDate] = useState<string>(() => getTomorrowDateIST());

  const [schedule, setSchedule] = useState<ScheduleResponse | null>(null);
  const [loadingSchedule, setLoadingSchedule] = useState(false);
  const [scheduleError, setScheduleError] = useState<string | null>(null);

  const loadSchedule = useCallback(async () => {
    if (!passcode.trim()) {
      setSchedule(null);
      setScheduleError(null);
      return;
    }

    setLoadingSchedule(true);
    setScheduleError(null);
    try {
      const data = await fetchSchedule(selectedDate, passcode);
      setSchedule(data);
    } catch (err) {
      if (err instanceof ApiError) {
        setScheduleError(err.status === 401 ? "Incorrect demo passcode." : err.message);
      } else {
        setScheduleError("Unable to load schedule.");
      }
    } finally {
      setLoadingSchedule(false);
    }
  }, [passcode, selectedDate]);

  useEffect(() => {
    if (!passcode.trim()) {
      setSchedule(null);
      setScheduleError(null);
      return;
    }
    const timer = window.setTimeout(() => {
      void loadSchedule();
    }, 250);
    return () => window.clearTimeout(timer);
  }, [passcode, selectedDate, loadSchedule]);

  function handleOrderReserved(dueDate: string) {
    if (dueDate && dueDate !== selectedDate) {
      setSelectedDate(dueDate);
    } else {
      void loadSchedule();
    }
  }

  return (
    <div className="app-shell">
      <header className="hero-bar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            BakeSlot
          </span>
          <div>
            <h1>Festive Promise Kitchen</h1>
            <p className="subtitle">One baker · One oven · One rider · Honest delivery slots (IST)</p>
          </div>
        </div>

        <div className="controls-bar">
          <label className="field control-field">
            <span>Kitchen Date</span>
            <input
              type="date"
              value={selectedDate}
              onChange={(e) => e.target.value && setSelectedDate(e.target.value)}
            />
          </label>

          <div className="field control-field passcode-field">
            <span>Demo Passcode</span>
            <div className="passcode-input-wrap">
              <input
                type={showPasscode ? "text" : "password"}
                placeholder="Enter passcode"
                autoComplete="off"
                value={passcode}
                onChange={(e) => setPasscode(e.target.value)}
              />
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setShowPasscode((prev) => !prev)}
              >
                {showPasscode ? "Hide" : "Show"}
              </button>
            </div>
          </div>
        </div>
      </header>

      {!passcode.trim() && (
        <div className="alert alert-warn unlock-banner" role="status">
          <span>Enter your kitchen demo passcode above to load {selectedDate}&apos;s schedule and take orders.</span>
        </div>
      )}

      <main className="main-grid">
        <div className="main-primary">
          <TimelinePanel
            date={selectedDate}
            schedule={schedule}
            loading={loadingSchedule}
            error={scheduleError}
            onRetry={() => void loadSchedule()}
          />
        </div>

        <div className="main-secondary">
          <OrderFormPanel
            selectedDate={selectedDate}
            passcode={passcode}
            onDateChange={setSelectedDate}
            onOrderReserved={handleOrderReserved}
          />
          <DisruptionPanel
            selectedDate={selectedDate}
            passcode={passcode}
            orders={schedule?.orders ?? []}
            onPlanApproved={() => void loadSchedule()}
          />
        </div>
      </main>
    </div>
  );
}
export default App;
