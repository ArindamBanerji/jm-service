export interface DashboardSpace {
  id: string;
  name: string;
  status: string;
  revision: number;
  categories: string[];
  actions: string[];
  factors: string[];
}

export interface CategoryAccuracy {
  category: string;
  total_decisions: number;
  verified: number;
  confirmed: number;
  accuracy: number | null;
  accuracy_pct: number | null;
  gate_status: "OPEN" | "CLOSED";
  theta_min: number | null;
  signal: number;
}

export interface DashboardOverview {
  space: DashboardSpace;
  total_decisions: number;
  verified: number;
  accuracy: number | null;
  accuracy_pct: number | null;
  conservation: "GREEN" | "AMBER" | "RED";
  gate_status: "OPEN" | "CLOSED";
  pending: number;
  categories: CategoryAccuracy[];
}

export interface GatePoint {
  receipt_id: string;
  timestamp: string;
  category: string;
  action: string;
  verified: boolean;
  correct: boolean | null;
  verdict: string | null;
  running_accuracy: number | null;
  running_accuracy_pct: number | null;
  theta_min: number | null;
  gate_status: "OPEN" | "CLOSED";
}

export interface RecentDecision {
  receipt_id: string;
  reference_id: string;
  timestamp: string;
  category: string;
  action: string;
  confidence: number;
  verified: boolean;
  correct: boolean | null;
  verdict: string | null;
}

export interface EntityListItem {
  id: string;
  name: string;
  display_name: string;
  entity_type: string;
  space_id: string | null;
  decisions: number;
  total_decisions: number;
  verified: number;
  confirmed: number;
  accuracy: number | null;
  accuracy_pct: number | null;
  last_activity: string | null;
  revision: number;
}

export interface EntityTimelineEvent {
  id: string | null;
  event_type: string;
  timestamp: string | null;
  source: string;
  event_data: Record<string, unknown>;
  receipt_id: string | null;
  valid_from: string | null;
  valid_to: string | null;
}

export interface EntityLink {
  linked_entity_id: string;
  linked_entity_name: string;
  link_type: string;
  strength: number | null;
  confidence: number | null;
  evidence_count: number | null;
  source: string;
}

export interface FactorImportance {
  factor: string;
  displacement: number;
  absolute_displacement: number;
  importance: number;
  missing: boolean;
  defaulted: boolean;
}

export interface EntityDetail {
  entity: EntityListItem;
  factor_importance: FactorImportance[];
  timeline: EntityTimelineEvent[];
  links: EntityLink[];
}

export interface RequestLogEntry {
  timestamp: string;
  method: string;
  path: string;
  status: number;
  latency_ms: number;
  tenant_id: string | null;
}
