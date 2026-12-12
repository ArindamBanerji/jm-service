import { useEffect, useState } from "react";
import {
  ArrowRight,
  Check,
  Clock3,
  Play,
  SlidersHorizontal,
} from "lucide-react";
import {
  api,
  errorText,
  label,
  pct,
  type Mode,
  type Page,
  type Score,
  type Values,
  type Verification,
} from "./api";
import { ModeBadge } from "./components/ModeBadge";
export type LogEntry = {
  enterprise: string;
  id: string;
  name: string;
  action: string;
  mode: Mode;
  receipt: string;
};
export function Scoring({
  enterprise,
  mode,
  log,
  record,
  refresh,
}: {
  enterprise: string;
  mode: Mode;
  log: LogEntry[];
  record: (e: LogEntry) => void;
  refresh: () => void;
}) {
  const [page, setPage] = useState<Page>(),
    [id, choose] = useState(""),
    [factors, setFactors] = useState<Values>({});
  const [score, setScore] = useState<Score>(),
    [verified, setVerified] = useState<Verification>(),
    [actual, setActual] = useState("");
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [attempt, retry] = useState(0);
  useEffect(() => {
    let active = true;
    api<Page>("enterprises/" + enterprise + "/initiatives?limit=150")
      .then((p) => {
        if (active) {
          setPage(p);
          choose(p.items[0]?.id ?? "");
          setFactors(p.items[0]?.factors ?? {});
          setError("");
        }
      })
      .catch((e) => active && setError(errorText(e)));
    return () => {
      active = false;
    };
  }, [enterprise, attempt]);
  const row = page?.items.find((r) => r.id === id);
  function invalidate() {
    setScore(undefined);
    setVerified(undefined);
    setError("");
  }
  async function submit() {
    if (!row) return;
    setBusy(true);
    invalidate();
    try {
      const s = await api<Score>("score", {
        enterprise,
        initiative_id: id,
        factors,
      });
      setScore(s);
      setActual(s.action);
      record({
        enterprise,
        id,
        name: row.label,
        action: s.action,
        mode: s.mode,
        receipt: s.receipt_id,
      });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  async function verify() {
    if (!score) return;
    setBusy(true);
    setError("");
    try {
      setVerified(
        await api<Verification>("verify", {
          receipt_id: score.receipt_id,
          executed_action: actual,
        })
      );
      refresh();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Live scoring</h1>
          <p>Adjust an initiative’s factors and verify the action taken.</p>
        </div>
        <ModeBadge mode={mode} />
      </div>
      {error && (
        <div role="alert" className="notice">
          {error}{" "}
          {!page && <button onClick={() => retry(attempt + 1)}>Retry</button>}
        </div>
      )}
      <div className="work-grid">
        <section className="panel padded">
          <div className="panel-title">
            <SlidersHorizontal size={18} />
            <h2>Initiative factors</h2>
          </div>
          <label className="field">
            Initiative
            <select
              disabled={busy || !page?.items.length}
              value={id}
              onChange={(ev) => {
                const r = page!.items.find((v) => v.id === ev.target.value)!;
                choose(r.id);
                setFactors(r.factors);
                invalidate();
              }}
            >
              {page?.items.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.id} · {r.label}
                </option>
              ))}
            </select>
          </label>
          {page && !page.items.length && <p>No initiatives available for this enterprise.</p>}
          {row && (
            <div className="brief">
              <strong>{label(row.category)}</strong>
              <p>{row.text}</p>
            </div>
          )}
          <div className="sliders">
            {row && page?.factors.map((f) => (
              <label key={f}>
                <span>
                  {label(f)}
                  <output>{factors[f].toFixed(2)}</output>
                </span>
                <input
                  disabled={busy}
                  type="range"
                  min="0"
                  max="1"
                  step=".001"
                  value={factors[f]}
                  aria-label={label(f)}
                  style={{
                    background: `linear-gradient(to right,var(--accent) ${
                      100 * factors[f]
                    }%,var(--border) ${100 * factors[f]}%)`,
                  }}
                  onChange={(e) => {
                    setFactors({ ...factors, [f]: Number(e.target.value) });
                    invalidate();
                  }}
                />
              </label>
            ))}
          </div>
          <button className="primary" onClick={submit} disabled={busy || !row}>
            <Play size={15} /> Score initiative
          </button>
        </section>
        <section className="panel padded">
          <div className="panel-title">
            <ArrowRight size={18} />
            <h2>Recommendation</h2>
          </div>
          {!score ? (
            <div className="empty">
              <SlidersHorizontal size={28} />
              <h3>{busy ? "Scoring initiative…" : "Ready to score"}</h3>
              <p>
                Score the selected initiative to see its action probabilities.
              </p>
            </div>
          ) : (
            <div aria-live="polite" className="result">
              <ModeBadge mode={score.mode} />
              <h3>{label(score.action)}</h3>
              <p>{pct(score.confidence)} confidence</p>
              <div className="probabilities">
                {Object.entries(score.probabilities)
                  .sort((a, b) => b[1] - a[1])
                  .map(([a, p]) => (
                    <div key={a}>
                      <div>
                        {label(a)}
                        <b>{pct(p)}</b>
                      </div>
                      <span className="track">
                        <i style={{ width: pct(p) }} />
                      </span>
                    </div>
                  ))}
              </div>
              <label className="field">
                Executed action
                <select
                  disabled={busy || !!verified}
                  value={actual}
                  onChange={(e) => setActual(e.target.value)}
                >
                  {page?.actions[row!.category].map((a) => (
                    <option key={a} value={a}>
                      {label(a)}
                    </option>
                  ))}
                </select>
              </label>
              <button
                className="secondary"
                disabled={busy || !!verified}
                onClick={verify}
              >
                <Check size={16} />
                {verified ? "Verified" : "Verify outcome"}
              </button>
              {verified && (
                <div className="verified">
                  <strong>
                    {verified.mode === "replay"
                      ? "Replay verification"
                      : "JM verification"}
                  </strong>
                  <p>
                    {verified.centroid_delta != null
                      ? "Local centroid shift · " +
                        verified.centroid_delta.toFixed(4)
                      : verified.learned
                      ? "JM updated the model · revision " + verified.revision
                      : "Outcome recorded · learning gate held"}
                  </p>
                  {verified.after && verified.before && (
                    <div
                      className="delta"
                      aria-label="Executed action centroid before and after"
                    >
                      {verified.after.map((v, i) => (
                        <div
                          key={i}
                          title={
                            label(page!.factors[i]) +
                            ": " +
                            verified.before![i].toFixed(3) +
                            " → " +
                            v.toFixed(3)
                          }
                        >
                          <i style={{ height: pct(verified.before![i]) }} />
                          <b style={{ height: pct(v) }} />
                        </div>
                      ))}
                    </div>
                  )}
                  {verified.after && <small>Six factor coordinates · light bars before verification, dark bars after.</small>}
                </div>
              )}
            </div>
          )}
        </section>
      </div>
      <div className="section-heading">
        <h2>Recent scores</h2>
        <span>Last five decisions</span>
      </div>
      <section className="panel history">
        {log.length ? (
          log.map((e) => (
            <div key={e.receipt}>
              <span>
                {e.name} <small>{e.enterprise}</small>
              </span>
              <b>{label(e.action)}</b>
              <ModeBadge mode={e.mode} />
            </div>
          ))
        ) : (
          <p>
            <Clock3 size={16} /> Your scored initiatives will appear here.
          </p>
        )}
      </section>
    </>
  );
}
