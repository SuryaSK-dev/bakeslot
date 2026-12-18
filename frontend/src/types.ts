export type Resource = "BAKER" | "OVEN" | "RIDER";
export type StepName = "prep" | "bake" | "decorate" | "ride";

export interface StepBlock {
  resource: Resource;
  start: string;
  end: string;
}

export interface ScheduleStep extends StepBlock {
  step: StepName;
}

export type ScheduleMap = Record<StepName, StepBlock>;

export interface ScheduleOrder {
  order_id: string;
  product: string;
  customisation?: string;
  status: string;
  due: string;
  version: number;
  schedule: ScheduleMap;
  steps: ScheduleStep[];
}

export interface ScheduleSlot {
  resource: Resource;
  time: string;
  start: string;
  end: string;
  kind: "order" | "outage";
  owner: string;
  step: string;
}

export interface ScheduleResponse {
  date: string;
  orders: ScheduleOrder[];
  slots: ScheduleSlot[];
}

export interface OrderSuccessResponse {
  order_id: string;
  product: string;
  customisation?: string;
  status: string;
  due: string;
  schedule: ScheduleMap;
  version: number;
  idempotent_replay: boolean;
}

export interface AlternativeSlot {
  due: string;
  schedule: ScheduleMap;
}

export interface OrderConflictResponse {
  error: "SLOT_CONFLICT";
  reason: string;
  next_slot: AlternativeSlot | null;
}

export type RecoveryOutcome = "KEPT_PROMISE" | "RESCHEDULED" | "UNFULFILLABLE";

export interface DisruptionChange {
  order_id: string;
  promised_due: string;
  outcome: RecoveryOutcome;
  old_schedule: ScheduleMap;
  new_due: string | null;
  new_schedule: ScheduleMap | null;
  reason: string | null;
  draft_message: string;
}

export interface DisruptionPlan {
  plan_id: string;
  status: "Proposed" | "Approved";
  outage: {
    outage_id: string;
    resource: Resource;
    start: string;
    end: string;
  };
  blocked_slots: Array<{ resource: Resource; start: string }>;
  changes: DisruptionChange[];
  unaffected_order_ids: string[];
  created_at: string;
  approved_at?: string;
  applied_items?: number;
  can_apply: boolean;
  can_apply_reason?: string;
}

export interface ParsedOrderResponse {
  product: string | null;
  due: string | null;
  customisation: string | null;
  confidence: number;
  missing: string[];
}
