import { VerificationTimeline } from "../components/VerificationTimeline";
import { useEffect, useRef, useState } from "react";
import replay from "../data/appointment_replay.json";
import { dealers } from "../data";

const presets = replay.factors;
type Factors = typeof presets;
type Outcome = "show" | "no_show";
type Rank = { action: string; probability: number; distance: number };
type Score = {
  receipt_id: string;
  action: string;
  confidence: number;
  ranked: Rank[];
  category?: string;
  revision: number;
  elapsed_ms?: number;
};
type Result = {
  verdict: string;
  gate: string;
  learned: boolean;
  before: number | null;
  after: number | null;
  revision: number;
  elapsed_ms?: number;
};
type Capture = { history: number; score: Score; show: Result; no_show: Result };
const cases: Record<string, Capture> = replay.cases;
const serviceValues: Record<string, number> = replay.services;
const services = Object.keys(serviceValues);
function presetFor(service: string): Factors {
  return { ...presets, repair_order_type: serviceValues[service] };
}
const human = (name: string) => name.replaceAll("_", " ");
function adapterEndpoint(step: "score" | "verify") {
  return new URL(
    "/cdk/live/" + step,
    import.meta.env.VITE_CDK_ADAPTER_ORIGIN || location.origin
  );
}
const percent = (n: number) => (n * 100).toFixed(1) + "%";

class Fallback extends Error {}
async function post(
  step: "score" | "verify",
  payload: unknown,
  signal: AbortSignal
) {
  const response = await fetch(adapterEndpoint(step), {
    method: "POST",
    credentials: "omit",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
    redirect: "error",
  });
  if (!response.headers.get("content-type")?.includes("application/json"))
    throw new Fallback("Adapter unavailable.");
  const data = await response.json();
  if (!response.ok || data?.replay !== false) {
    const last = ["ready", "scored", "verified", "gate"].includes(
      data?.last_step
    )
      ? data.last_step
      : "unknown";
    const verified =
      last === "verified" && typeof data.learned === "boolean"
        ? " · " + data.verdict + " · learned " + data.learned
        : "";
    throw new Fallback(
      "Last live step: " +
        last +
        verified +
        ". " +
        (data?.reason || "Adapter unavailable.")
    );
  }
  return data;
}

export function LiveScreen() {
  const [dealer, setDealer] = useState("honda_dallas");
  const [service, setService] = useState(services[0]);
  const [factors, setFactors] = useState<Factors>(() => presetFor(services[0]));
  const [mode, setMode] = useState<"live" | "replay">("replay");
  const [score, setScore] = useState<Score | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const operation = useRef<string | null>(null);
  const pending = useRef<AbortController | null>(null);
  const example = cases[dealer + "__" + service];
  useEffect(() => () => pending.current?.abort(), []);

  function clear() {
    setScore(null);
    setResult(null);
    setNotice("");
  }
  function next() {
    clear();
    operation.current = null;
  }
  async function run(outcome?: Outcome) {
    if (pending.current) return;
    if (mode === "replay") {
      if (outcome) setResult(example[outcome]);
      else setScore(example.score);
      return;
    }
    const controller = new AbortController();
    pending.current = controller;
    const timer = window.setTimeout(() => controller.abort(), 15000);
    setBusy(true);
    try {
      if (!outcome) {
        operation.current ??= crypto.randomUUID();
        const data = await post(
          "score",
          { request_id: operation.current, dealer, service, factors },
          controller.signal
        );
        if (
          typeof data.receipt_id !== "string" ||
          !Number.isFinite(data.confidence) ||
          !Array.isArray(data.ranked)
        )
          throw new Fallback("Score response unavailable.");
        setScore(data);
      } else if (score) {
        const data = await post(
          "verify",
          { receipt_id: score.receipt_id, outcome },
          controller.signal
        );
        if (
          typeof data.learned !== "boolean" ||
          !["OPEN", "CLOSED"].includes(data.gate)
        )
          throw new Fallback("Gate response unavailable.");
        setResult(data);
      }
    } catch (error) {
      setNotice(
        (error instanceof Fallback
          ? error.message
          : "Last confirmed live step: " + (score ? "scored" : "ready") + ".") +
          " Showing a separate preset replay for this rooftop and service."
      );
      setMode("replay");
      setFactors(presetFor(service));
      setScore(example.score);
      setResult(outcome ? example[outcome] : null);
    } finally {
      clearTimeout(timer);
      pending.current = null;
      setBusy(false);
    }
  }

  return (
    <>
      <div className="intro">
        <h1>
          Score an Appointment. <span>Watch It Learn.</span>
        </h1>
        <p>
          Score a synthetic booking, verify attendance and inspect the gate and
          centroid.
        </p>
      </div>
      <div className="two-panel sales-panels">
        <section className="card panel">
          <h2>Appointment</h2>
          <fieldset className="appointment" disabled={busy}>
            <label>
              Source
              <select
                value={mode}
                onChange={(e) => {
                  next();
                  if (e.target.value === "replay") setFactors(presetFor(service));
                  setMode(e.target.value === "live" ? "live" : "replay");
                }}
              >
                <option value="replay">Precomputed replay</option>
                <option value="live">Live JM API</option>
              </select>
            </label>
            <label>
              Dealer
              <select
                value={dealer}
                onChange={(e) => {
                  next();
                  setDealer(e.target.value);
                }}
              >
                {dealers.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Service type
              <select
                value={service}
                onChange={(e) => {
                  next();
                  setService(e.target.value);
                  setFactors({
                    ...factors,
                    repair_order_type: serviceValues[e.target.value],
                  });
                }}
              >
                {services.map((s) => (
                  <option key={s} value={s}>
                    {human(s)}
                  </option>
                ))}
              </select>
            </label>
            {(Object.keys(presets) as (keyof Factors)[]).map((name) => (
              <label key={name} className="slider">
                <span>{human(name)}</span>
                <output>{factors[name].toFixed(2)}</output>
                <input
                  disabled={mode === "replay"}
                  name={name}
                  aria-label={human(name)}
                  type="range"
                  min="0"
                  max="1"
                  step={
                    name === "repair_order_type"
                      ? 1 / (services.length - 1)
                      : 0.01
                  }
                  value={factors[name]}
                  onChange={(e) => {
                    next();
                    let value = Number(e.target.value);
                    if (name === "repair_order_type") {
                      const selected =
                        services[Math.round(value * (services.length - 1))];
                      setService(selected);
                      value = serviceValues[selected];
                    }
                    setFactors({ ...factors, [name]: value });
                  }}
                />
              </label>
            ))}
            <button type="button" disabled={!!score} onClick={() => void run()}>
              Score
            </button>
            {score && (
              <button className="secondary" onClick={next}>
                New appointment
              </button>
            )}
          </fieldset>
        </section>
        <section className="card panel live-output" aria-live="polite">
          <h2>Decision receipt</h2>
          <strong className={"mode " + (mode === "live" && score ? "live" : "standby")}>
            {mode === "replay" ? "REPLAY MODE" : score ? "LIVE JM API" : "Live selected · awaiting score"}
          </strong>
          {notice && <p role="status">{notice}</p>}
          {mode === "replay" && (
            <p>
              Recorded synthetic preset with {example.history} prior
              confirmations. Slider edits apply in live mode. Recorded inputs:{" "}
              {Object.entries(presetFor(service))
                .map(([k, v]) => human(k) + " " + v)
                .join(", ")}
              .
            </p>
          )}
          {busy && <p>Waiting for hosted JM…</p>}
          {!score && !busy && (
            <p>Score the appointment to compare eligible slots.</p>
          )}
          {score && (
            <>
              <h3>{human(score.action)}</h3>
              <p>Recommendation confidence · {percent(score.confidence)}</p>
              {score.category && score.category !== dealer + "__" + service && (
                <p>
                  Existing JM service bucket ·{" "}
                  {human(score.category.split("__")[1])}. This bucket shares a
                  gate across repair types.
                </p>
              )}
              <small>
                Receipt <code>{score.receipt_id}</code> · Revision{" "}
                {score.revision}
              </small>
              {score.elapsed_ms !== undefined && (
                <p>Adapter score round trip · {score.elapsed_ms} ms</p>
              )}
              <ol>
                {score.ranked.map((r) => (
                  <li key={r.action}>
                    {human(r.action)} · {percent(r.probability)}
                  </li>
                ))}
              </ol>
            </>
          )}
          <VerificationTimeline />
          {score && !result && (
            <div className="actions">
              <button disabled={busy} onClick={() => void run("show")}>
                Customer showed up
              </button>
              <button
                className="secondary"
                disabled={busy}
                onClick={() => void run("no_show")}
              >
                Customer no-showed
              </button>
            </div>
          )}
          {result && (
            <>
              <h3>Verification</h3>
              <p>
                <b>{result.verdict}</b> · Learned {String(result.learned)} ·
                Gate <b>{result.gate}</b> · Revision {result.revision}
              </p>
              {result.verdict === "NO_LABEL" && (
                <p>
                  A missed appointment does not establish which alternative slot
                  would have worked.
                </p>
              )}
              <h4>Prior show rate centroid</h4>
              {result.before != null && result.after != null ? (
                [
                  ["Before", result.before],
                  ["After", result.after],
                ].map(([name, n]) => (
                  <label className="shift" key={name}>
                    {name}
                    <meter min="0" max="1" value={Number(n)} />
                    <span>{Number(n).toFixed(5)}</span>
                  </label>
                ))
              ) : (
                <p>Matching revision coordinates are unavailable.</p>
              )}
              {result.elapsed_ms !== undefined && (
                <p>Verification and gate round trip · {result.elapsed_ms} ms</p>
              )}
            </>
          )}
        </section>
      </div>
    </>
  );
}
