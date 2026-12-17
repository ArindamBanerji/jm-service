import type { CategoryAccuracy, ConnectorStatus, DashboardOverview, DreamStatus, EntityDetail, EntityListItem, EntityTimelineEvent, FeedbackQueueItem, GatePoint, GraduationTransition, MergeCandidate, RecentDecision, RequestLogEntry } from "./types";

function authHeaders(): Record<string, string> {
  const key = window.localStorage.getItem("jm_api_key");
  if (!key) return {};
  if (key === "demo-owner-a" || key === "demo-owner-b") return { "X-API-Key": key };
  return { Authorization: `Bearer ${key}` };
}

async function get<T>(path: string, params: Record<string, string> = {}): Promise<T> {
  const query = new URLSearchParams(params).toString();
  const response = await fetch(`/jm/v1/dashboard/${path}${query ? `?${query}` : ""}`, {
    headers: authHeaders(),
  });
  if (!response.ok) throw new Error(`Dashboard request failed (${response.status})`);
  return (await response.json()) as T;
}

async function getRoot<T>(path: string, params: Record<string, string> = {}): Promise<T> {
  const query = new URLSearchParams(params).toString();
  const response = await fetch(`/jm/v1/${path}${query ? `?${query}` : ""}`, { headers: authHeaders() });
  if (!response.ok) throw new Error(`Dashboard request failed (${response.status})`);
  return (await response.json()) as T;
}

export const getOverview = () => get<DashboardOverview>("overview");
export const getAccuracy = (spaceId: string) => get<{ items: CategoryAccuracy[] }>("accuracy-by-category", { space_id: spaceId });
export const getGateTimeline = (spaceId: string) => get<{ items: GatePoint[] }>("gate-timeline", { space_id: spaceId });
export const getRecentDecisions = (spaceId: string) => get<{ items: RecentDecision[] }>("recent-decisions", { space_id: spaceId, limit: "20" });
export const getGraduation = (spaceId: string) => getRoot<{ items: GraduationTransition[] }>(`spaces/${spaceId}/graduation`);
export const getEntities = (search = "", limit = "50") => get<{ items: EntityListItem[]; next_cursor: string | null; total: number }>("entities", { search, limit });
export const getEntityDetail = (entityId: string) => get<EntityDetail>(`entities/${entityId}/detail`);
export const getEntityTimeline = (entityId: string) => get<{ items: EntityTimelineEvent[] }>(`entities/${entityId}/timeline`, { limit: "100" });
export const getRequestLog = (filter = "") => get<{ items: RequestLogEntry[] }>("request-log", {
  ...(filter ? { filter } : {}), limit: "50",
});
export const getConnectorStatuses = () => get<{ items: ConnectorStatus[] }>("connectors");
export const syncConnector = (name: string) => post<{ connector: ConnectorStatus }>(`connectors/${name}/sync`);
export const getDreamStatus = () => get<DreamStatus>("dream");
export const triggerDream = () => post<DreamStatus>("dream/trigger");
export const getFeedbackQueue = () => get<{ items: FeedbackQueueItem[] }>("feedback-queue", { limit: "20" });
export const resolveFeedback = (id: string, action: "confirm" | "override" | "skip") => post(`feedback/${id}/resolve`, { action });
export const getMergeCandidates = () => get<{ items: MergeCandidate[] }>("merge-candidates", { limit: "20" });
export const resolveMerge = (id: string, action: "merge" | "reject" | "defer") => post(`merge/${id}/resolve`, { action });

async function post<T = unknown>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(`/jm/v1/dashboard/${path}`, {
    method: "POST", headers: { "Content-Type": "application/json", ...authHeaders() },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`Dashboard request failed (${response.status})`);
  return (await response.json()) as T;
}
