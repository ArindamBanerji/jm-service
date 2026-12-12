import raw from "./data/replay.json" with { type: "json" };
import type { Enterprise, Initiative, Score, Stall, Summary, Values, Verification } from "./api";

type Model = { mu: number[][]; weights: number[]; temperature: number; pull: number; push: number; override: number | null };
type Item = Initiative & { enterprise: string };
type Snapshot = {
  enterprises: Enterprise[]; summary: Summary; stall: Stall; items: Item[];
  actions: Record<string, string[]>; factors: string[]; maxStep: number;
  spaces: Record<string, Record<string, Model>>;
};
const data = raw as unknown as Snapshot;
type Decision = { row: Item; factors: number[]; predicted: number; verification?: Verification; executed?: string };
const receipts = new Map<string, Decision>();
const latest = new Map<string, Score & { factors: Values }>();
let sequence = 0;

export function replayScore(body: { enterprise: string; initiative_id: string; factors: Values }): Score {
  const row = data.items.find(i => i.id === body.initiative_id && i.enterprise === body.enterprise);
  if (!row) throw new Error("Unknown portfolio initiative.");
  const factors = data.factors.map(name => body.factors[name]);
  if (Object.keys(body.factors).length !== factors.length || factors.some(v => !Number.isFinite(v) || v < 0 || v > 1))
    throw new Error("Supply all six factors in the range 0–1.");
  const { mu, weights, temperature } = data.spaces[row.enterprise][row.category];
  const actions = data.actions[row.category];
  const distances = mu.map(center => center.reduce((sum, m, i) => sum + weights[i] * (factors[i] - m) ** 2, 0));
  const best = Math.min(...distances);
  const predicted = distances.indexOf(best);
  const exp = distances.map(d => Math.exp((best - d) / temperature));
  const total = exp.reduce((sum, v) => sum + v, 0);
  const id = "replay-" + (++sequence);
  receipts.set(id, { row, factors, predicted });
  if (receipts.size > 2048) receipts.delete(receipts.keys().next().value!);
  const score: Score = { mode: "replay", receipt_id: id, action: actions[predicted],
    confidence: exp[predicted] / total, probabilities: Object.fromEntries(actions.map((a,i) => [a, exp[i] / total])) };
  latest.set(row.id, { ...score, factors: { ...body.factors } });
  return score;
}

export function replayVerify(body: { receipt_id: string; executed_action: string }): Verification {
  const receipt = receipts.get(body.receipt_id);
  if (!receipt) throw new Error("Expired replay receipt.");
  const { row, factors, predicted } = receipt;
  const actual = data.actions[row.category].indexOf(body.executed_action);
  if (actual < 0) throw new Error("Ineligible action.");
  if (receipt.verification) {
    if (receipt.executed !== body.executed_action) throw new Error("Receipt already verified with another action.");
    return receipt.verification;
  }
  // The adapter applies one update to a copy of the fitted model for each receipt.
  const model = data.spaces[row.enterprise][row.category];
  const maxWeight = Math.max(...model.weights, 1e-9);
  const before = model.mu[actual];
  let normSquared = 0;
  const after = model.mu.map((center, action) => center.map((v, i) => {
    let rate = 0;
    if (action === actual) rate = actual === predicted ? model.pull : model.override ?? model.pull;
    else if (action === predicted) rate = -(model.override ?? model.push);
    const step = rate * (model.weights[i] / maxWeight) * (factors[i] - v);
    const dest = Math.max(0, Math.min(1, v + Math.max(-data.maxStep, Math.min(data.maxStep, step))));
    normSquared += (dest - v) ** 2;
    return dest;
  }));
  receipt.executed = body.executed_action;
  return receipt.verification = { verified: true, mode: "replay", revision: null, learned: normSquared > 0,
    centroid_delta: Math.sqrt(normSquared), before, after: after[actual] };
}

export function replayRead(path: string): unknown {
  const [route, query] = path.split("?");
  const params = new URLSearchParams(query);
  if (route === "health") return { status: "ok", mode: "replay", jm_available: false, enterprises_loaded: data.enterprises.length };
  if (route === "enterprises") return data.enterprises.map(e => {
    const first = data.items.find(i => i.enterprise === e.name);
    const score = first && latest.get(first.id);
    return score ? { ...e, tango: { ...e.tango, confidence: score.confidence, mode: score.mode } } : e;
  });
  if (route === "experiments/summary") return data.summary;
  if (route === "transfer/comparison") return data.summary["EX-5"];
  if (route === "propagation/simulate" && (!params.has("stalled_initiative_id") || params.get("stalled_initiative_id") === data.stall.root.id)) return data.stall;
  const [resource, name, list] = route.split("/");
  const enterprise = data.enterprises.find(e => e.name === name);
  if (enterprise) {
    if (resource === "factor-importance") return { ranking: data.summary["EX-2"].rankings[name], enterprise: name, source: "EX-2" };
    if (resource === "conservation") return { enterprise: name, categories: enterprise.gate_status, source: enterprise.gate_source };
    if (resource === "enterprises" && list === "initiatives") {
      const items = data.items.filter(r => r.enterprise === name);
      const offset = Number(params.get("offset") ?? 0), limit = Number(params.get("limit") ?? 25);
      return { total: items.length, offset, factors: data.factors, actions: data.actions,
        items: items.slice(offset, offset + limit).map(r => ({ ...r, ...latest.get(r.id) })) };
    }
  }
  throw new Error("Unknown replay request.");
}
