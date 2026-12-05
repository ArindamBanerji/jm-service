export type ScoreInput = {
  spaceId: string;
  reference: { reference_id: string; reference_tags?: string[] };
  category: string;
  factors: Record<string, number>;
  idempotencyKey?: string;
};

export type ScoreResponse = Record<string, unknown> & {
  receipt_id: string;
};

export type ToolCall = {
  type: "function";
  function: { name: string; arguments: string | Record<string, unknown> };
};

export class JmProviderError extends Error {
  readonly status: number;
  readonly body: unknown;
  readonly retryAfter?: string;

  constructor(status: number, body: unknown, retryAfter?: string) {
    super(`jm-service request failed with HTTP ${status}`);
    this.name = "JmProviderError";
    this.status = status;
    this.body = body;
    this.retryAfter = retryAfter;
  }
}

export type JmProvider = {
  score(input: ScoreInput): Promise<ScoreResponse>;
  toolCall(call: ToolCall): Promise<ScoreResponse>;
};

export function createJmProvider(options: {
  baseUrl: string;
  apiKey: string;
  fetchImpl?: typeof fetch;
}): JmProvider {
  const baseUrl = options.baseUrl.replace(/\/$/, "");
  const fetchImpl = options.fetchImpl ?? fetch;

  const score = async (input: ScoreInput): Promise<ScoreResponse> => {
    const { spaceId, idempotencyKey, ...body } = input;
    const response = await fetchImpl(`${baseUrl}/v1/spaces/${encodeURIComponent(spaceId)}/score`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${options.apiKey}`,
        "Content-Type": "application/json",
        "Idempotency-Key": idempotencyKey ?? crypto.randomUUID(),
      },
      body: JSON.stringify(body),
    });
    const payload: unknown = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new JmProviderError(response.status, payload, response.headers.get("Retry-After") ?? undefined);
    }
    if (typeof payload !== "object" || payload === null || !("receipt_id" in payload)) {
      throw new JmProviderError(502, { detail: "Invalid score response" });
    }
    return payload as ScoreResponse;
  };

  return {
    score,
    toolCall: async (call) => {
      if (call.type !== "function" || !["score", "jm_score"].includes(call.function.name)) {
        throw new JmProviderError(422, { detail: "Unsupported tool call" });
      }
      const args = typeof call.function.arguments === "string"
        ? JSON.parse(call.function.arguments) as ScoreInput
        : call.function.arguments as unknown as ScoreInput;
      return score(args);
    },
  };
}
