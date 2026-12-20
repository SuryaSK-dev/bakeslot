import { RefreshCw, X } from "lucide-react";
import { useMemo, useState, type CSSProperties } from "react";
import type {
  DisruptionPlan,
  Resource,
  ScheduleMap,
  ScheduleOrder,
  ScheduleResponse,
  ScheduleSlot,
  StepName,
} from "../types";
import { formatProductName, formatTimeIST } from "../utils";
import { ORDER_THREAD_PALETTE, buildOrderColorMap } from "./OrdersLedger";

interface TimelinePanelProps {
  date: string;
  schedule: ScheduleResponse | null;
  loading: boolean;
  hasPasscode: boolean;
  isAuthError: boolean;
  loadEpoch: number;
  recentlyBookedOrderId: string | null;
  disruptionPreview: DisruptionPlan | null;
  settledOrderIds: Set<string>;
  highlightedOrderId: string | null;
  onHighlightOrder: (orderId: string | null) => void;
  onRetry: () => void;
}

interface TimelineBlock {
  key: string;
  resource: Resource;
  startIdx: number;
  span: number;
  kind: "order" | "outage" | "ghost";
  owner: string;
  step: string;
  startIso: string;
  endIso: string;
  dueIso: string | null;
  oldStartIdx?: number;
  oldResource?: Resource;
  isUnfulfillable?: boolean;
}

interface OrderThreadGeometry {
  orderId: string;
  color: string;
  dueIso: string;
  points: {
    prep: { startSlot: number; endSlot: number };
    bake: { startSlot: number; endSlot: number };
    decorate: { startSlot: number; endSlot: number };
    ride: { startSlot: number; endSlot: number };
  };
}

const RESOURCES: Array<{ key: Resource; label: string; hours: string; offDutyUntilSlot: number }> = [
  { key: "BAKER", label: "Baker", hours: "06:00–21:00", offDutyUntilSlot: 0 },
  { key: "OVEN", label: "Oven", hours: "06:00–21:00", offDutyUntilSlot: 0 },
  { key: "RIDER", label: "Rider", hours: "09:00–21:00", offDutyUntilSlot: 12 },
];

const TOTAL_SLOTS = 60; // 06:00 to 21:00 in 15-min increments
const HOUR_MARKS = [6, 8, 10, 12, 14, 16, 18, 20];
const STEP_ORDER: StepName[] = ["prep", "bake", "decorate", "ride"];

// Must match CSS track height (62px) + row gap (10px) = 72px step, total 206px.
const SVG_VIEWBOX_W = 1200;
const SVG_VIEWBOX_H = 206;
const RESOURCE_CENTER_Y: Record<Resource, number> = {
  BAKER: 31,
  OVEN: 103,
  RIDER: 175,
};

function toIstParts(iso: string): { dateStr: string; minutesFromSix: number } | null {
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return null;
  const ist = new Date(ms + 330 * 60 * 1000);
  const y = ist.getUTCFullYear();
  const m = String(ist.getUTCMonth() + 1).padStart(2, "0");
  const d = String(ist.getUTCDate()).padStart(2, "0");
  const mins = ist.getUTCHours() * 60 + ist.getUTCMinutes();
  return { dateStr: `${y}-${m}-${d}`, minutesFromSix: mins - 360 };
}

function isoRangeToSlots(
  startIso: string,
  endIso: string,
  targetDate: string,
): { startIdx: number; span: number } | null {
  const s = toIstParts(startIso);
  const e = toIstParts(endIso);
  if (!s || !e || s.dateStr !== targetDate) return null;
  const startIdx = Math.max(0, Math.floor(s.minutesFromSix / 15));
  const endIdx = Math.min(TOTAL_SLOTS, Math.ceil(e.minutesFromSix / 15));
  if (endIdx <= startIdx || startIdx >= TOTAL_SLOTS || endIdx <= 0) return null;
  return { startIdx, span: endIdx - startIdx };
}

function slotIndexFromHHMM(hhmm: string): number {
  const hour = Number(hhmm.slice(0, 2));
  const minute = Number(hhmm.slice(2, 4));
  return (hour - 6) * 4 + Math.floor(minute / 15);
}

function getTodayAndMinutesIST(): { dateStr: string; minutesSinceMidnight: number } {
  const ist = new Date(Date.now() + 330 * 60 * 1000);
  const y = ist.getUTCFullYear();
  const m = String(ist.getUTCMonth() + 1).padStart(2, "0");
  const d = String(ist.getUTCDate()).padStart(2, "0");
  return {
    dateStr: `${y}-${m}-${d}`,
    minutesSinceMidnight: ist.getUTCHours() * 60 + ist.getUTCMinutes(),
  };
}

function mergeOutageSlots(slots: ScheduleSlot[], resource: Resource): TimelineBlock[] {
  const sorted = slots
    .filter((s) => s.resource === resource && s.kind === "outage")
    .map((s) => ({ slot: s, idx: slotIndexFromHHMM(s.time) }))
    .filter((entry) => entry.idx >= 0 && entry.idx < TOTAL_SLOTS)
    .sort((a, b) => a.idx - b.idx);

  const blocks: TimelineBlock[] = [];
  for (const { slot, idx } of sorted) {
    const prev = blocks[blocks.length - 1];
    if (prev && idx === prev.startIdx + prev.span && prev.owner === slot.owner) {
      prev.span += 1;
      prev.endIso = slot.end;
    } else {
      blocks.push({
        key: `outage-${resource}-${slot.owner}-${idx}`,
        resource,
        startIdx: idx,
        span: 1,
        kind: "outage",
        owner: slot.owner,
        step: "outage",
        startIso: slot.start,
        endIso: slot.end,
        dueIso: null,
      });
    }
  }
  return blocks;
}

function buildThreadPath(geom: OrderThreadGeometry): string {
  const slotToX = (slot: number) => (slot / TOTAL_SLOTS) * SVG_VIEWBOX_W;
  const { prep, bake, decorate, ride } = geom.points;

  const p0x = slotToX(prep.startSlot);
  const p1x = slotToX(prep.endSlot);
  const b0x = slotToX(bake.startSlot);
  const b1x = slotToX(bake.endSlot);
  const d0x = slotToX(decorate.startSlot);
  const d1x = slotToX(decorate.endSlot);
  const r0x = slotToX(ride.startSlot);
  const r1x = slotToX(ride.endSlot);

  const yB = RESOURCE_CENTER_Y.BAKER;
  const yO = RESOURCE_CENTER_Y.OVEN;
  const yR = RESOURCE_CENTER_Y.RIDER;

  const mx1 = (p1x + b0x) / 2;
  const mx2 = (b1x + d0x) / 2;
  const mx3 = (d1x + r0x) / 2;

  return [
    `M ${p0x.toFixed(1)} ${yB}`,
    `L ${p1x.toFixed(1)} ${yB}`,
    `C ${mx1.toFixed(1)} ${yB}, ${mx1.toFixed(1)} ${yO}, ${b0x.toFixed(1)} ${yO}`,
    `L ${b1x.toFixed(1)} ${yO}`,
    `C ${mx2.toFixed(1)} ${yO}, ${mx2.toFixed(1)} ${yB}, ${d0x.toFixed(1)} ${yB}`,
    `L ${d1x.toFixed(1)} ${yB}`,
    `C ${mx3.toFixed(1)} ${yB}, ${mx3.toFixed(1)} ${yR}, ${r0x.toFixed(1)} ${yR}`,
    `L ${r1x.toFixed(1)} ${yR}`,
  ].join(" ");
}

function scheduleMapToThreadPoints(
  sched: ScheduleMap,
  targetDate: string,
): OrderThreadGeometry["points"] | null {
  const prep = isoRangeToSlots(sched.prep.start, sched.prep.end, targetDate);
  const bake = isoRangeToSlots(sched.bake.start, sched.bake.end, targetDate);
  const decorate = isoRangeToSlots(sched.decorate.start, sched.decorate.end, targetDate);
  const ride = isoRangeToSlots(sched.ride.start, sched.ride.end, targetDate);
  if (!prep || !bake || !decorate || !ride) return null;
  return {
    prep: { startSlot: prep.startIdx, endSlot: prep.startIdx + prep.span },
    bake: { startSlot: bake.startIdx, endSlot: bake.startIdx + bake.span },
    decorate: { startSlot: decorate.startIdx, endSlot: decorate.startIdx + decorate.span },
    ride: { startSlot: ride.startIdx, endSlot: ride.startIdx + ride.span },
  };
}

export function TimelinePanel({
  date,
  schedule,
  loading,
  hasPasscode,
  isAuthError,
  loadEpoch,
  recentlyBookedOrderId,
  disruptionPreview,
  settledOrderIds,
  highlightedOrderId,
  onHighlightOrder,
  onRetry,
}: TimelinePanelProps) {
  const [selectedTip, setSelectedTip] = useState<{
    title: string;
    detail: string;
  } | null>(null);

  const orders = schedule?.orders ?? [];
  const slots = schedule?.slots ?? [];
  const colorMap = useMemo(() => buildOrderColorMap(orders), [orders]);

  const orderById = useMemo(() => {
    const map = new Map<string, ScheduleOrder>();
    for (const o of orders) map.set(o.order_id, o);
    return map;
  }, [orders]);

  const activePreview =
    disruptionPreview && disruptionPreview.status === "Proposed" ? disruptionPreview : null;

  const previewChangeByOrder = useMemo(() => {
    const map = new Map<string, DisruptionPlan["changes"][number]>();
    if (!activePreview) return map;
    for (const ch of activePreview.changes) {
      map.set(ch.order_id, ch);
    }
    return map;
  }, [activePreview]);

  // Build blocks and continuous colour threads across Baker / Oven / Rider
  const { blocksByResource, threadGeometries } = useMemo(() => {
    const byRes = new Map<Resource, TimelineBlock[]>([
      ["BAKER", []],
      ["OVEN", []],
      ["RIDER", []],
    ]);
    const threads: OrderThreadGeometry[] = [];

    // Existing saved outage blocks
    for (const res of RESOURCES) {
      byRes.get(res.key)!.push(...mergeOutageSlots(slots, res.key));
    }

    // Proposed outage overlay during disruption preview
    if (activePreview) {
      const outageSlots = isoRangeToSlots(
        activePreview.outage.start,
        activePreview.outage.end,
        date,
      );
      if (outageSlots) {
        byRes.get(activePreview.outage.resource)!.push({
          key: `preview-outage-${activePreview.plan_id}`,
          resource: activePreview.outage.resource,
          startIdx: outageSlots.startIdx,
          span: outageSlots.span,
          kind: "outage",
          owner: activePreview.outage.outage_id,
          step: "proposed outage",
          startIso: activePreview.outage.start,
          endIso: activePreview.outage.end,
          dueIso: null,
        });
      }
    }

    // Order step blocks + threads
    for (const order of orders) {
      const color = colorMap.get(order.order_id) ?? ORDER_THREAD_PALETTE[0];
      const change = previewChangeByOrder.get(order.order_id);

      if (change) {
        // Render OLD positions as ghost outlines
        for (const stepName of STEP_ORDER) {
          const oldBlock = change.old_schedule[stepName];
          const oldBounds = isoRangeToSlots(oldBlock.start, oldBlock.end, date);
          if (oldBounds) {
            byRes.get(oldBlock.resource)!.push({
              key: `ghost-${order.order_id}-${stepName}`,
              resource: oldBlock.resource,
              startIdx: oldBounds.startIdx,
              span: oldBounds.span,
              kind: "ghost",
              owner: order.order_id,
              step: stepName,
              startIso: oldBlock.start,
              endIso: oldBlock.end,
              dueIso: order.due,
              isUnfulfillable: change.outcome === "UNFULFILLABLE",
            });
          }
        }

        // Render NEW positions animated from old positions (if fulfillable)
        if (change.new_schedule && change.new_due) {
          for (const stepName of STEP_ORDER) {
            const newBlock = change.new_schedule[stepName];
            const oldBlock = change.old_schedule[stepName];
            const newBounds = isoRangeToSlots(newBlock.start, newBlock.end, date);
            const oldBounds = isoRangeToSlots(oldBlock.start, oldBlock.end, date);
            if (newBounds) {
              byRes.get(newBlock.resource)!.push({
                key: `new-${order.order_id}-${stepName}-${activePreview?.plan_id ?? ""}`,
                resource: newBlock.resource,
                startIdx: newBounds.startIdx,
                span: newBounds.span,
                kind: "order",
                owner: order.order_id,
                step: stepName,
                startIso: newBlock.start,
                endIso: newBlock.end,
                dueIso: change.new_due,
                oldStartIdx: oldBounds?.startIdx,
                oldResource: oldBlock.resource,
              });
            }
          }
          const pts = scheduleMapToThreadPoints(change.new_schedule, date);
          if (pts) {
            threads.push({ orderId: order.order_id, color, dueIso: change.new_due, points: pts });
          }
        }
        continue;
      }

      // Standard confirmed order blocks (skip Unfulfillable blocks that have no slots)
      if (order.status.toLowerCase() === "unfulfillable") continue;

      for (const stepName of STEP_ORDER) {
        const blk = order.schedule[stepName];
        const bounds = isoRangeToSlots(blk.start, blk.end, date);
        if (bounds) {
          byRes.get(blk.resource)!.push({
            key: `ord-${order.order_id}-${stepName}`,
            resource: blk.resource,
            startIdx: bounds.startIdx,
            span: bounds.span,
            kind: "order",
            owner: order.order_id,
            step: stepName,
            startIso: blk.start,
            endIso: blk.end,
            dueIso: order.due,
          });
        }
      }

      const pts = scheduleMapToThreadPoints(order.schedule, date);
      if (pts) {
        threads.push({ orderId: order.order_id, color, dueIso: order.due, points: pts });
      }
    }

    // Sort blocks cleanly inside each row for predictable stagger order
    for (const list of byRes.values()) {
      list.sort((a, b) => a.startIdx - b.startIdx || a.owner.localeCompare(b.owner));
    }

    return { blocksByResource: byRes, threadGeometries: threads };
  }, [orders, slots, colorMap, activePreview, previewChangeByOrder, date]);

  const nowMarkerPct = useMemo(() => {
    const { dateStr, minutesSinceMidnight } = getTodayAndMinutesIST();
    if (date !== dateStr) return null;
    if (minutesSinceMidnight < 360 || minutesSinceMidnight > 1260) return null;
    return ((minutesSinceMidnight - 360) / 900) * 100;
  }, [date]);

  function showTooltip(block: TimelineBlock, resourceLabel: string) {
    const range = `${formatTimeIST(block.startIso)} – ${formatTimeIST(block.endIso)}`;
    if (block.kind === "outage") {
      setSelectedTip({
        title: `${resourceLabel} · ${block.step === "proposed outage" ? "Proposed Outage" : "Outage"}`,
        detail: range,
      });
      return;
    }
    const order = orderById.get(block.owner);
    const product = order ? formatProductName(order.product) : "Booked Cake";
    const stepLabel = block.step.charAt(0).toUpperCase() + block.step.slice(1);
    const prefix = block.kind === "ghost" ? "Original " : "";
    const duePart = block.dueIso ? ` · Due ${formatTimeIST(block.dueIso)}` : "";
    setSelectedTip({
      title: `${product} · ${prefix}${stepLabel}`,
      detail: `${resourceLabel} · ${range}${duePart}`,
    });
  }

  return (
    <section className="timeline-hero-section" aria-labelledby="timeline-heading">
      <div className="timeline-bar-head">
        <div>
          <p className="eyebrow">
            Production Board · Baker &amp; Oven 06:00–21:00 · Rider 09:00–21:00 IST
          </p>
          <h2 id="timeline-heading" className="section-title">
            Kitchen timeline for <span className="tabular">{date}</span>
          </h2>
        </div>

        <div className="timeline-head-actions">
          {activePreview && (
            <span className="meta-pill meta-pill-warn">
              Previewing {activePreview.outage.resource} outage · dashed = original
            </span>
          )}
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={onRetry}
            disabled={loading || !hasPasscode}
            aria-label="Refresh kitchen schedule"
          >
            <RefreshCw size={14} strokeWidth={1.5} aria-hidden="true" />
            <span>{loading ? "Refreshing" : "Refresh"}</span>
          </button>
        </div>
      </div>

      {loading && !schedule ? (
        <div className="timeline-loading" aria-busy="true" aria-label="Loading timeline">
          <div className="skeleton-track" />
          <div className="skeleton-track" />
          <div className="skeleton-track" />
        </div>
      ) : (
        <div className={`timeline-wrap ${!hasPasscode || isAuthError ? "timeline-locked" : ""}`}>
          <div className="timeline-scroll" aria-label="Resource timeline from 06:00 to 21:00">
            <div className="timeline-canvas" key={`${date}-${loadEpoch}`}>
              {/* Hour axis */}
              <div className="tl-axis-row">
                <div className="tl-label tl-label-axis" />
                <div className="tl-axis-track">
                  {HOUR_MARKS.map((h) => {
                    const leftPct = (((h - 6) * 4) / TOTAL_SLOTS) * 100;
                    const transform =
                      h === 6 ? "none" : h === 20 ? "translateX(-22%)" : "translateX(-50%)";
                    return (
                      <span
                        key={h}
                        className="tl-hour-tick tabular"
                        style={{ left: `${leftPct}%`, transform }}
                      >
                        {String(h).padStart(2, "0")}:00
                      </span>
                    );
                  })}
                </div>
              </div>

              {/* Tracks + Continuous Colour Threads SVG Layer */}
              <div className="tl-rows-stage">
                <div className="tl-tracks-overlay" aria-hidden="true">
                  {nowMarkerPct !== null && (
                    <div className="tl-now-line" style={{ left: `${nowMarkerPct}%` }}>
                      <span className="tl-now-tag">NOW</span>
                    </div>
                  )}

                  {threadGeometries.length > 0 && (
                    <svg
                      viewBox={`0 0 ${SVG_VIEWBOX_W} ${SVG_VIEWBOX_H}`}
                      preserveAspectRatio="none"
                      className="tl-threads-svg"
                    >
                      {threadGeometries.map((geom) => {
                        const isActive = highlightedOrderId === geom.orderId;
                        const isDimmed =
                          highlightedOrderId !== null && highlightedOrderId !== geom.orderId;
                        return (
                          <path
                            key={geom.orderId}
                            d={buildThreadPath(geom)}
                            fill="none"
                            stroke={geom.color}
                            strokeWidth={isActive ? 2.6 : 1.75}
                            strokeOpacity={isDimmed ? 0.16 : isActive ? 0.95 : 0.65}
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            vectorEffect="non-scaling-stroke"
                          />
                        );
                      })}
                    </svg>
                  )}
                </div>

                {RESOURCES.map((res) => {
                  const blocks = blocksByResource.get(res.key) ?? [];
                  return (
                    <div key={res.key} className="tl-row">
                      <div className="tl-label">
                        <span className="tl-label-name">{res.label}</span>
                        <span className="tl-label-hours tabular">{res.hours}</span>
                      </div>

                      <div className="tl-track">
                        <div className="tl-hairlines" aria-hidden="true">
                          {Array.from({ length: TOTAL_SLOTS }, (_, idx) => (
                            <div
                              key={idx}
                              className={`tl-cell ${idx < res.offDutyUntilSlot ? "tl-offduty" : ""}`}
                            />
                          ))}
                        </div>

                        <div className="tl-blocks">
                          {blocks.map((block, bIdx) => {
                            if (block.kind === "ghost") {
                              const order = orderById.get(block.owner);
                              const product = order ? formatProductName(order.product) : "Order";
                              const threadColor =
                                colorMap.get(block.owner) ?? ORDER_THREAD_PALETTE[0];
                              const ariaText = `Original ${product} ${block.step} ${formatTimeIST(block.startIso)} to ${formatTimeIST(block.endIso)}`;
                              return (
                                <button
                                  key={block.key}
                                  type="button"
                                  className={`tl-block tl-block-ghost ${
                                    block.isUnfulfillable ? "tl-block-ghost-unfulfillable" : ""
                                  }`}
                                  style={
                                    {
                                      gridColumn: `${block.startIdx + 1} / span ${block.span}`,
                                      "--thread-color": threadColor,
                                    } as CSSProperties
                                  }
                                  aria-label={ariaText}
                                  title={ariaText}
                                  onMouseEnter={() => {
                                    onHighlightOrder(block.owner);
                                    showTooltip(block, res.label);
                                  }}
                                  onMouseLeave={() => onHighlightOrder(null)}
                                  onFocus={() => showTooltip(block, res.label)}
                                  onClick={() => showTooltip(block, res.label)}
                                >
                                  <span className="tl-block-product">{product}</span>
                                  <span className="tl-block-due tabular">
                                    {block.isUnfulfillable ? "Unfulfillable" : "Was here"}
                                  </span>
                                </button>
                              );
                            }

                            if (block.kind === "outage") {
                              const ariaText = `${res.label} ${block.step} ${formatTimeIST(block.startIso)} to ${formatTimeIST(block.endIso)}`;
                              return (
                                <button
                                  key={block.key}
                                  type="button"
                                  className="tl-block tl-block-outage"
                                  style={
                                    {
                                      gridColumn: `${block.startIdx + 1} / span ${block.span}`,
                                      "--stagger": `${Math.min(bIdx * 18, 220)}ms`,
                                    } as CSSProperties
                                  }
                                  aria-label={ariaText}
                                  title={ariaText}
                                  onMouseEnter={() => showTooltip(block, res.label)}
                                  onFocus={() => showTooltip(block, res.label)}
                                  onClick={() => showTooltip(block, res.label)}
                                >
                                  <span className="tl-block-product">
                                    {block.step === "proposed outage" ? "Proposed outage" : "Outage"}
                                  </span>
                                  <span className="tl-block-due tabular">
                                    {formatTimeIST(block.startIso)}
                                  </span>
                                </button>
                              );
                            }

                            const order = orderById.get(block.owner);
                            const product = order ? formatProductName(order.product) : "Cake";
                            const dueText = block.dueIso ? formatTimeIST(block.dueIso) : "";
                            const threadColor =
                              colorMap.get(block.owner) ?? ORDER_THREAD_PALETTE[0];
                            const isNew = recentlyBookedOrderId === block.owner;
                            const isSettled = settledOrderIds.has(block.owner);
                            const isHighlighted = highlightedOrderId === block.owner;
                            const isDimmed =
                              highlightedOrderId !== null && highlightedOrderId !== block.owner;

                            const movedSlots =
                              block.oldStartIdx !== undefined
                                ? block.oldStartIdx - block.startIdx
                                : 0;
                            const isMovingPreview =
                              activePreview !== null &&
                              block.oldStartIdx !== undefined &&
                              (movedSlots !== 0 || block.oldResource !== block.resource);

                            const cls = [
                              "tl-block",
                              `tl-block-${block.step}`,
                              isNew ? "tl-block-booked" : "",
                              isSettled ? "tl-block-settled" : "",
                              isMovingPreview ? "tl-block-moving" : "",
                              isHighlighted ? "tl-block-active" : "",
                              isDimmed ? "tl-block-dimmed" : "",
                            ]
                              .filter(Boolean)
                              .join(" ");

                            const ariaText = `${product}, ${block.step}, ${formatTimeIST(block.startIso)} to ${formatTimeIST(block.endIso)}, delivery ${dueText}`;

                            return (
                              <button
                                key={block.key}
                                type="button"
                                className={cls}
                                style={
                                  {
                                    gridColumn: `${block.startIdx + 1} / span ${block.span}`,
                                    "--thread-color": threadColor,
                                    "--stagger": `${Math.min(bIdx * 18, 220)}ms`,
                                    "--dx-slots": movedSlots,
                                    "--span-slots": block.span,
                                  } as CSSProperties
                                }
                                aria-label={ariaText}
                                title={ariaText}
                                onMouseEnter={() => {
                                  onHighlightOrder(block.owner);
                                  showTooltip(block, res.label);
                                }}
                                onMouseLeave={() => onHighlightOrder(null)}
                                onFocus={() => {
                                  onHighlightOrder(block.owner);
                                  showTooltip(block, res.label);
                                }}
                                onBlur={() => onHighlightOrder(null)}
                                onClick={() => showTooltip(block, res.label)}
                              >
                                <span className="tl-block-product">{product}</span>
                                <span className="tl-block-due tabular">{dueText}</span>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>

          <div className="tl-footer-bar">
            <div className="tl-legend">
              <span className="tl-legend-item">
                <i className="swatch tl-block-prep" />
                Prep
              </span>
              <span className="tl-legend-item">
                <i className="swatch tl-block-bake" />
                Bake
              </span>
              <span className="tl-legend-item">
                <i className="swatch tl-block-decorate" />
                Decorate
              </span>
              <span className="tl-legend-item">
                <i className="swatch tl-block-ride" />
                Ride
              </span>
              <span className="tl-legend-item">
                <i className="swatch tl-block-outage" />
                Outage
              </span>
              <span className="tl-legend-item tl-legend-thread">
                <i className="swatch-thread" />
                Order thread
              </span>
            </div>

            {selectedTip && (
              <div className="tl-tooltip" role="status">
                <span>
                  <strong>{selectedTip.title}</strong>{" "}
                  <span className="muted-note tabular">· {selectedTip.detail}</span>
                </span>
                <button
                  type="button"
                  className="icon-toggle"
                  aria-label="Close slot details"
                  onClick={() => setSelectedTip(null)}
                >
                  <X size={14} strokeWidth={1.5} aria-hidden="true" />
                </button>
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
