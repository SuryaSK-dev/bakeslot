import type {
  DisruptionPlan,
  OrderConflictResponse,
  OrderSuccessResponse,
  ParsedOrderResponse,
  Resource,
  ScheduleResponse,
} from "./types";

export class ApiError extends Error {
  status: number;
  code: string;
  payload: Record<string, unknown> | null;

  constructor(status: number, code: string, message: string, payload: Record<string, unknown> | null = null) {
    super(message);
    this.status = status;
    this.code = code;
    this.payload = payload;
  }
}

function getBaseUrl(): string {
  if (import.meta.env.MODE === "emulator") return "/api";
  const raw = (import.meta.env.VITE_API_URL as string | undefined) ?? "";
  const trimmed = raw.trim().replace(/\/+$/, "");
  if (!trimmed) {
    throw new ApiError(0, "MISSING_API_URL", "VITE_API_URL is not configured.");
  }
  return trimmed;
}

export async function requestJson<T>(
  path: string,
  passcode: string,
  init: RequestInit = {},
): Promise<{ status: number; data: T }> {
  // Resolve every practice request before building an API URL or auth headers.
  // A worker failure must surface in the demo, never retry against the live kitchen.
  if (import.meta.env.MODE === "guest") {
    const {practiceRequest} = await import("./guestClient");
    const {status,data} = await practiceRequest(path,init.body);
    if(status >= 400) throw new ApiError(status, String(data.error || "DEMO"), String(data.message || "Please review this request."), data);
    return {status,data:data as T};
  }
  const url = `${getBaseUrl()}${path}`;
  const headers = new Headers(init.headers);
  if (import.meta.env.MODE !== "emulator" && import.meta.env.VITE_COGNITO_CLIENT)
    headers.set("Authorization", "Bearer " + passcode);
  else headers.set("X-Demo-Passcode", passcode);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let response: Response;
  try {
    response = await fetch(url, { ...init, headers, cache: "no-store" });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "Check your connection and try again.");
  }

  let parsed: Record<string, unknown> | null = null;
  try {
    parsed = (await response.json()) as Record<string, unknown>;
  } catch {
    parsed = null;
  }

  if (!response.ok) {
    const code = typeof parsed?.error === "string" ? parsed.error : `HTTP_${response.status}`;
    const msg =
      typeof parsed?.message === "string"
        ? parsed.message
        : `Request failed with status ${response.status}`;
    const friendly: Record<number, string> = {
      429: "Too many requests. Wait a few seconds and try again.",
      503: "The kitchen service is busy. Please retry in a moment.",
    };
    throw new ApiError(response.status, code, friendly[response.status] ?? msg, parsed);
  }

  return { status: response.status, data: parsed as T };
}

export async function fetchSchedule(date: string, passcode: string): Promise<ScheduleResponse> {
  const { data } = await requestJson<ScheduleResponse>(
    `/schedule?date=${encodeURIComponent(date)}`,
    passcode,
    { method: "GET" },
  );
  return data;
}

export type CreateOrderResult =
  | { kind: "reserved"; order: OrderSuccessResponse }
  | { kind: "conflict"; conflict: OrderConflictResponse };

export async function createOrder(
  params: {
    product: string;
    due: string;
    customisation?: string;
    idempotencyKey: string;
  },
  passcode: string,
): Promise<CreateOrderResult> {
  const payload: Record<string, string> = {
    product: params.product,
    due: params.due,
  };
  if (params.customisation && params.customisation.trim()) {
    payload.customisation = params.customisation.trim();
  }

  try {
    const { data } = await requestJson<OrderSuccessResponse>("/orders", passcode, {
      method: "POST",
      headers: {
        "Idempotency-Key": params.idempotencyKey,
      },
      body: JSON.stringify(payload),
    });
    return { kind: "reserved", order: data };
  } catch (err) {
    if (err instanceof ApiError && err.status === 409 && err.payload) {
      return {
        kind: "conflict",
        conflict: err.payload as unknown as OrderConflictResponse,
      };
    }
    throw err;
  }
}

export async function createDisruption(
  params: { resource: Resource; start: string; end: string },
  passcode: string,
): Promise<DisruptionPlan> {
  const { data } = await requestJson<DisruptionPlan>("/disruptions", passcode, {
    method: "POST",
    body: JSON.stringify(params),
  });
  return data;
}

export async function approveDisruption(planId: string, passcode: string): Promise<DisruptionPlan> {
  const { data } = await requestJson<DisruptionPlan>(
    `/disruptions/${encodeURIComponent(planId)}/approve`,
    passcode,
    { method: "POST" },
  );
  return data;
}

export async function parseOrderMessage(text: string, passcode: string): Promise<ParsedOrderResponse> {
  const { data } = await requestJson<ParsedOrderResponse>("/parse-order", passcode, {
    method: "POST",
    body: JSON.stringify({ text }),
  });
  return data;
}
