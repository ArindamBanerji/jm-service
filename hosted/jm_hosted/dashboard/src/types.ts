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
