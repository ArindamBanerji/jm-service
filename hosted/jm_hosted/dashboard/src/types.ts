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

export interface GraduationTransition {
  id: string;
  category_id: string;
  previous_level: "SHADOW" | "PROPOSE" | "ACT";
  new_level: "SHADOW" | "PROPOSE" | "ACT";
  timestamp: string;
  evidence_snapshot: {
    verified_count: number;
    correct_count: number;
    accuracy: number;
    wilson_lower_bound: number;
    conservation_check: string;
    theta_min: number | null;
  };
  trigger: string;
  receipt_id: string | null;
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

export interface ConnectorStatus {
  name: string;
  label: string;
  status: string;
  mode: "live" | "mock" | string;
  last_sync: string | null;
  event_count: number;
  error_count: number;
  last_error: string | null;
  syncing: boolean;
}

export interface DreamStatus {
  tenant_id: string;
  last_run: string | null;
  queue_depth: number;
  events_processed: number;
  entities_enriched: number;
  patterns_found: number;
}

export interface FeedbackQueueItem {
  id: string;
  receipt_id: string;
  category: string | null;
  action: string | null;
  preferred_action: string;
  confidence: number | null;
  created_at: string | null;
}

export interface MergeCandidate {
  id: string;
  entity_a: { id: string; name: string };
  entity_b: { id: string; name: string };
  confidence: number;
  source: string;
  match_method: string;
}
