import type { DisruptionChange, Resource } from "./types";

export const PRODUCTS = [
  { value: "chocolate cake", label: "Chocolate Cake" },
  { value: "vanilla cake", label: "Vanilla Cake" },
  { value: "red velvet cake", label: "Red Velvet Cake" },
  { value: "cake", label: "Classic Cake" },
] as const;

export function getTomorrowDateIST(): string {
  const todayIST = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
  const [y, m, d] = todayIST.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + 1)).toISOString().slice(0, 10);
}

export function buildIstIso(dateStr: string, hhmm: string): string {
  return `${dateStr}T${hhmm}:00+05:30`;
}

export function buildTimeOptions(startHour: number, endHour: number): string[] {
  const options: string[] = [];
  for (let h = startHour; h <= endHour; h++) {
    for (let m = 0; m < 60; m += 15) {
      if (h === endHour && m > 0) continue;
      options.push(`${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`);
    }
  }
  return options;
}

export function formatTimeIST(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  }).format(date);
}

export function formatDateIST(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata",
    day: "numeric",
    month: "short",
  }).format(date);
}

export function formatProductName(product: string): string {
  return product
    .split(" ")
    .filter(Boolean)
    .map((word) => word[0].toUpperCase() + word.slice(1))
    .join(" ");
}

export function reasonLabel(reason: string): string {
  const labels: Record<string, string> = {
    PAST_DUE: "Requested time is already in the past",
    OUTSIDE_HOURS: "Outside kitchen or delivery hours (09:00-21:00 IST)",
    RIDER_BUSY: "Delivery rider is booked for that window",
    DECORATE_BUSY: "Baker is booked too close to delivery",
    OVEN_BUSY: "Oven is full before decoration",
    PREP_BUSY: "Baker is full for prep before baking",
    TOO_SOON: "Not enough lead time (needs 3h 30m)",
  };
  return labels[reason] ?? reason;
}

export function buildOrderConfirmationMessage(
  product: string,
  dueIso: string,
  customisation?: string,
): string {
  const productText = formatProductName(product);
  const customNote = customisation?.trim() ? ` (${customisation.trim()})` : "";
  return `Hi! Your ${productText}${customNote} is confirmed for delivery on ${formatDateIST(dueIso)} at ${formatTimeIST(dueIso)}.`;
}

export function buildCustomerRecoveryMessage(
  change: DisruptionChange,
  product: string,
  outageResource: Resource,
): string {
  const productText = formatProductName(product);
  const resourceText = outageResource.toLowerCase();
  const oldDate = formatDateIST(change.promised_due);
  const oldTime = formatTimeIST(change.promised_due);

  if (change.outcome === "KEPT_PROMISE") {
    return `Hi! Quick update on your ${productText}: we had a ${resourceText} delay, but your delivery is still on track for ${oldTime} on ${oldDate}.`;
  }
  if (change.outcome === "RESCHEDULED" && change.new_due) {
    const newDate = formatDateIST(change.new_due);
    const newTime = formatTimeIST(change.new_due);
    const dateSuffix = newDate === oldDate ? `on ${newDate}` : `on ${newDate}`;
    return `Hi! Sorry for the hiccup — due to a ${resourceText} issue, your ${productText} delivery moved from ${oldTime} to ${newTime} ${dateSuffix}. Please let us know if that works!`;
  }
  return `Hi! We're very sorry — due to an unexpected ${resourceText} breakdown, we won't be able to deliver your ${productText} at ${oldTime} on ${oldDate}. Please reply so we can move it to another day or cancel.`;
}
