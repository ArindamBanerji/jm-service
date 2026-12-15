import type { CategoryAccuracy, DashboardOverview, EntityDetail, EntityListItem, EntityTimelineEvent, GatePoint, RecentDecision, RequestLogEntry } from "./types";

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
export const getEntities = (search = "", limit = "50") => get<{ items: EntityListItem[]; next_cursor: string | null; total: number }>("entities", { search, limit });
export const getEntityDetail = (entityId: string) => get<EntityDetail>(`entities/${entityId}/detail`);
export const getEntityTimeline = (entityId: string) => get<{ items: EntityTimelineEvent[] }>(`entities/${entityId}/timeline`, { limit: "100" });
export const getRequestLog = (filter = "") => get<{ items: RequestLogEntry[] }>("request-log", { filter, limit: "50" });
