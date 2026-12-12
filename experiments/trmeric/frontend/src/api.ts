import { replayRead, replayScore, replayVerify } from "./replay";
export type Mode = "live" | "replay";
export type Gate = "OPEN" | "CLOSED";
export type Values = Record<string, number>;
export type Enterprise = {
  name: string;
  count: number;
  accuracy: number;
  top_factor: string;
  gate_status: Record<string, Gate>;
  gate_source: string;
  tango: { confidence: number; gate: Gate; initiative: string; mode: Mode };
};
export type Score = {
  action: string;
  confidence: number;
  probabilities: Values;
  mode: Mode;
  receipt_id: string;
};
export type Verification = {
  verified: boolean;
  mode: Mode;
  learned: boolean;
  revision: number | null;
  centroid_delta: number | null;
  before?: number[];
  after?: number[];
};
export type Initiative = {
  id: string;
  label: string;
  category: string;
  factors: Values;
  text: string;
  action: string;
  confidence: number;
};
export type Page = {
  total: number;
  items: Initiative[];
  factors: string[];
  actions: Record<string, string[]>;
};
export type Rank = { factor: string; importance: number };
export type Transfer = {
  decisions: number;
  cold: number;
  novatech: number;
  blended: number;
  jm: number | null;
};
export type Curve = {
  decisions: number;
  gae_mean: number;
  frozen_mean: number;
};
export type Summary = {
  "EX-1": { series: Curve[]; crossing: number | null; seeds: number };
  "EX-2": { rankings: Record<string, Rank[]>; trained: number };
  "EX-3": {
    pre: number;
    post: number;
    break_at: number;
    latency: number | null;
    series: { decisions: number; accuracy: number }[];
  };
  "EX-4": {
    label: string;
    changed: number;
    total: number;
    direct_changed: number;
    closed_categories: string[];
  };
  "EX-5": { series: Transfer[]; seeds: number };
};
export type GraphNode = {
  id: string;
  enterprise: string;
  category: string;
  label: string;
};
export type Effect = GraphNode & {
  changed: boolean;
  direct: boolean;
  impact: number;
  paths: { nodes: string[] }[];
  independent: { action: string };
  propagated: { action: string };
};
export type Stall = {
  label: string;
  root: { id: string; planned: string; verified: string };
  graph: {
    nodes: GraphNode[];
    edges: { source: string; target: string; relationship: string }[];
  };
  effects: Effect[];
  closed_categories: string[];
  gates_before: Record<string, { status: Gate }>;
  pooled_gates_after: Record<string, { status: Gate }>;
  gates_after: Record<string, { status: Gate }>;
  downstream_changed: number;
};
export type Health = {
  mode: Mode;
  jm_available: boolean;
  enterprises_loaded: number;
};
export const pct = (n: number, digits = 1) => (100 * n).toFixed(digits) + "%";
export const label = (s: string) =>
  s.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
const requested = new URLSearchParams(location.search).get("mode");
const configured = import.meta.env.VITE_TRMERIC_API_BASE as string | undefined;
const base = (configured || "/trmeric/api").replace(/\/$/, "");
const wantsLive = requested !== "replay" && Boolean(configured || requested === "live");
let connected = false;
let initialized: Promise<void> | undefined;
const listeners = new Set<() => void>();
export const activeMode = (): Mode => connected ? "live" : "replay";
export const subscribeMode = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};
function useConnection(live: boolean) {
  if (connected === live) return;
  connected = live;
  listeners.forEach(listener => listener());
}

class Unavailable extends Error {}

async function request<T>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(base + "/" + path, {
      method: body === undefined ? "GET" : "POST",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(15000),
      credentials: "omit",
      redirect: "error",
    });
  } catch {
    throw new Unavailable("The adapter could not confirm the request.");
  }
  if (response.status >= 500 || !response.headers.get("content-type")?.includes("application/json"))
    throw new Unavailable("The adapter is unavailable.");
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    throw new Error(typeof problem?.detail === "string" ? problem.detail : "Portfolio request failed (" + response.status + ").");
  }
  return response.json() as Promise<T>;
}

export function connect(): Promise<void> {
  return initialized ??= (async () => {
    if (!wantsLive) return;
    try {
      const health = await request<Health>("health");
      useConnection(health.mode === "live" && health.jm_available);
    } catch { /* The local portfolio stays available when the adapter is offline. */ }
  })();
}

export function connectionNotice(): string {
  return wantsLive && !connected ? "Live scoring unavailable. Showing the bundled replay." : "";
}

export async function api<T>(path: string, body?: unknown): Promise<T> {
  if (path === "verify" && body) {
    const outcome = body as Parameters<typeof replayVerify>[0];
    // Hosted receipts always return to their issuer; a failed verification stays retryable.
    return outcome.receipt_id.startsWith("replay-") ? replayVerify(outcome) as T : request<T>(path, body);
  }
  if (connected) {
    try {
      if (path !== "score") return await request<T>(path, body);
      const result = await request<Score>(path, body);
      if (result.mode === "live") return result as T;
    } catch (error) {
      if (!(error instanceof Unavailable)) throw error;
    }
    useConnection(false);
  }
  if (path === "score") return replayScore(body as Parameters<typeof replayScore>[0]) as T;
  return replayRead(path) as T;
}
export const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "The adapter could not be reached.";
