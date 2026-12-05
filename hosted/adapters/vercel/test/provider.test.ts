import { describe, expect, it } from "vitest";
import { createJmProvider, JmProviderError, type ScoreInput } from "../src/index.js";

const input: ScoreInput = {
  spaceId: "space-1",
  reference: { reference_id: "case-1", reference_tags: ["demo"] },
  category: "discovery",
  factors: { query_length: 0.4 },
};

function response(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });
}

describe("jm-service Vercel consumer contract", () => {
  it("returns a valid receipt", async () => {
    const provider = createJmProvider({ baseUrl: "https://jm.test", apiKey: "key", fetchImpl: async () => response(200, { receipt_id: "r-1", action: "alpha_75" }) });
    await expect(provider.score(input)).resolves.toMatchObject({ receipt_id: "r-1" });
  });

  it("maps invalid API keys to a 401 provider error", async () => {
    const provider = createJmProvider({ baseUrl: "https://jm.test", apiKey: "bad", fetchImpl: async () => response(401, { detail: "invalid token" }) });
    await expect(provider.score(input)).rejects.toMatchObject({ status: 401 });
  });

  it("maps quota exhaustion to 402", async () => {
    const provider = createJmProvider({ baseUrl: "https://jm.test", apiKey: "key", fetchImpl: async () => response(402, { detail: "quota exceeded" }) });
    await expect(provider.score(input)).rejects.toBeInstanceOf(JmProviderError);
    await expect(provider.score(input)).rejects.toMatchObject({ status: 402 });
  });

  it("maps validation failures to 422", async () => {
    const provider = createJmProvider({ baseUrl: "https://jm.test", apiKey: "key", fetchImpl: async () => response(422, { detail: "invalid factors" }) });
    await expect(provider.score(input)).rejects.toMatchObject({ status: 422 });
  });

  it("preserves 429 and Retry-After for rate-limited consumers", async () => {
    const provider = createJmProvider({ baseUrl: "https://jm.test", apiKey: "key", fetchImpl: async () => response(429, { detail: "slow down" }, { "Retry-After": "30" }) });
    await expect(provider.score(input)).rejects.toMatchObject({ status: 429, retryAfter: "30" });
  });
});
