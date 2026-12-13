export type FixedOpsKind = "attendance" | "acceptance";
export type FixedOpsScoreRequest = {
  scenario: "CDK-06" | "CDK-08" | "CDK-09" | "CDK-10" | "CDK-11";
  store: string;
  kind: FixedOpsKind;
  category: string;
  case_id: string;
  idempotency_key: string;
  factors: [number, number, number, number, number, number];
};

/** Live calls are explicit; importing this module never makes a network request. */
export async function scoreFixedOps(
  request: FixedOpsScoreRequest,
  endpoint = "/cdk/live/fixed-ops/score",
): Promise<Record<string, unknown>> {
  const response = await fetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
  });
  if (!response.ok) throw new Error(`fixed-ops score failed (${response.status})`);
  return (await response.json()) as Record<string, unknown>;
}

export async function verifyFixedOps(
  receipt_id: string,
  executed_action: string,
  outcome_ref: string,
  idempotency_key: string,
  endpoint = "/cdk/live/fixed-ops/verify",
): Promise<Record<string, unknown>> {
  const response = await fetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ receipt_id, executed_action, outcome_ref, idempotency_key }),
  });
  if (!response.ok) throw new Error(`fixed-ops verify failed (${response.status})`);
  return (await response.json()) as Record<string, unknown>;
}

export type FixedOpsEvent = Record<string, unknown>;
export type EventConnection = { close: () => void };
export type LedgerOptions = { category?: string; cursor?: string; limit?: number };

function httpUrl(path: string): string {
  return `${import.meta.env.BASE_URL.replace(/\/$/, "")}${path.replace(/^\//, "")}`;
}

function websocketUrl(path: string): string {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}${httpUrl(path)}`;
}

/** Connect only when live mode is selected; retry at most three times. */
export function connectEvents(
  scenario: string,
  store: string,
  onEvent: (event: FixedOpsEvent) => void,
  onError: (error: Event) => void,
  lastSequence?: number,
): EventConnection {
  let socket: WebSocket | undefined;
  let stopped = false;
  let retries = 0;
  let sequence = lastSequence ?? 0;
  const connect = (cursor: number) => {
    if (stopped) return;
    socket = new WebSocket(websocketUrl("/live/fixed-ops/events"));
    socket.onopen = () => {
      retries = 0;
      socket?.send(JSON.stringify({ scenario, store, last_sequence: cursor }));
    };
    socket.onmessage = (message) => {
      try {
        const event = JSON.parse(message.data as string) as FixedOpsEvent;
        if (typeof event.sequence === "number") {
          // Reconnect from the last committed event, not the original cursor.
          sequence = Math.max(sequence, event.sequence);
        }
        onEvent(event);
      }
      catch (error) { onError(error as Event); }
    };
    socket.onerror = (event) => onError(event);
    socket.onclose = () => {
      if (!stopped && retries < 3) {
        const delay = 250 * 2 ** retries;
        retries += 1;
        window.setTimeout(() => connect(sequence), delay);
      }
    };
  };
  connect(lastSequence ?? 0);
  return { close: () => { stopped = true; socket?.close(); } };
}

async function getJson(path: string): Promise<Record<string, unknown>> {
  const response = await fetch(httpUrl(path));
  if (!response.ok) throw new Error(`fixed-ops request failed (${response.status})`);
  return (await response.json()) as Record<string, unknown>;
}

export function fetchGates(scenario: string, store: string) {
  return getJson(`/live/fixed-ops/gates?scenario=${encodeURIComponent(scenario)}&store=${encodeURIComponent(store)}`);
}

export function fetchFactorRanking(scenario: string, store: string) {
  return getJson(`/live/fixed-ops/factor-ranking?scenario=${encodeURIComponent(scenario)}&store=${encodeURIComponent(store)}`);
}

export function fetchLedger(store: string, period: string, options: LedgerOptions = {}) {
  const params = new URLSearchParams({ store, period });
  if (options.category) params.set("category", options.category);
  if (options.cursor) params.set("cursor", options.cursor);
  if (options.limit !== undefined) params.set("limit", String(options.limit));
  return getJson(`/live/fixed-ops/ledger?${params.toString()}`);
}

export function fetchSnapshot() {
  return getJson("/live/fixed-ops/snapshot");
}

