import type { CategoryAccuracy, DashboardOverview, GatePoint, RecentDecision } from "./types";

const apiKey = (): string => window.localStorage.getItem("jm_api_key") ?? "";

async function get<T>(path: string, params: Record<string, string> = {}): Promise<T> {
  const query = new URLSearchParams(params).toString();
  const response = await fetch(`/v1/dashboard/${path}${query ? `?${query}` : ""}`, {
    headers: apiKey() ? { "X-API-Key": apiKey() } : {},
  });
  if (!response.ok) throw new Error(`Dashboard request failed (${response.status})`);
  return (await response.json()) as T;
}

export const getOverview = () => get<DashboardOverview>("overview");
export const getAccuracy = (spaceId: string) => get<{ items: CategoryAccuracy[] }>("accuracy-by-category", { space_id: spaceId });
export const getGateTimeline = (spaceId: string) => get<{ items: GatePoint[] }>("gate-timeline", { space_id: spaceId });
export const getRecentDecisions = (spaceId: string) => get<{ items: RecentDecision[] }>("recent-decisions", { space_id: spaceId, limit: "20" });
