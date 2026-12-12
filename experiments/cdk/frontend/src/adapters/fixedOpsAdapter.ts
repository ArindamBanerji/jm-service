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

