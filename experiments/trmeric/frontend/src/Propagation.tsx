import { useEffect, useState } from "react";
import { ArrowRight, GitFork, Pause, RotateCcw } from "lucide-react";
import { api, errorText, label, type Stall } from "./api";
import { ConservationBadge } from "./components/ConservationBadge";
function DependencyGraph({
  data,
  active,
  enterprise,
}: {
  data: Stall;
  active: boolean;
  enterprise: string;
}) {
  const { nodes, edges } = data.graph;
  if (!nodes.length) return <p>Dependency graph unavailable.</p>;
  const effects = new Map(data.effects.map((e) => [e.id, e]));
  const levels = nodes.map((n) => {
    const e = effects.get(n.id);
    return n.id === data.root.id ? 0 : e?.direct ? 1 : e?.paths.length ? 2 : 3;
  });
  const xy = nodes.map((_, i) => {
    const col = levels[i],
      same = levels.filter((x) => x === col).length;
    return {
      x: 16 + col * 226,
      y:
        35 +
        ((levels.slice(0, i).filter((x) => x === col).length + 0.5) * 313) /
          same,
    };
  });
  const pos = new Map(nodes.map((n, i) => [n.id, xy[i]]));
  return (
    <div className="graph-scroll">
      <svg
        className="dependency-graph"
        viewBox="0 0 900 355"
        role="img"
        aria-label={`Dependency graph with ${nodes.length} initiatives and ${edges.length} directed edges`}
      >
        <defs>
          <marker
            id="edgeArrow"
            viewBox="0 0 8 8"
            refX="7"
            refY="4"
            markerWidth="5"
            markerHeight="5"
            orient="auto"
          >
            <path d="M0 0 L8 4 L0 8" fill="var(--edge)" />
          </marker>
        </defs>
        {[
          "Source initiative",
          "Direct dependencies",
          "Indirect dependencies",
          "Independent controls",
        ].map((s, i) => (
          <text key={s} className="column-label" x={16 + i * 226} y={17}>
            {s}
          </text>
        ))}
        {edges.map((e) => {
          const a = pos.get(e.source)!,
            b = pos.get(e.target)!;
          return (
            <path
              key={e.source + e.target}
              className={"edge" + (active ? " active" : "")}
              d={`M ${a.x + 185} ${a.y} C ${a.x + 207} ${a.y}, ${b.x - 20} ${
                b.y
              }, ${b.x - 3} ${b.y}`}
              markerEnd="url(#edgeArrow)"
            >
              <title>{label(e.relationship)}</title>
            </path>
          );
        })}
        {nodes.map((n, i) => {
          const e = effects.get(n.id),
            root = n.id === data.root.id;
          const state =
            active && (root || e?.paths.length)
              ? root
                ? "stalled"
                : e?.changed
                ? "changed"
                : "impacted"
              : "normal";
          return (
            <g
              key={n.id}
              data-node={n.id}
              className={
                "graph-node " +
                state +
                (n.enterprise !== enterprise ? " outside" : "")
              }
              style={{
                transitionDelay: active ? levels[i] * 130 + "ms" : "0ms",
              }}
              transform={`translate(${xy[i].x} ${xy[i].y})`}
            >
              <title>{n.label + " · " + n.enterprise}</title>
              <rect y="-19" width="185" height="38" rx="6" />
              <text x="8" y="-1">
                {n.label}
              </text>
              <text x="8" y="12" className="node-detail">
                {root
                  ? active
                    ? data.root.verified
                    : data.root.planned
                  : active && e?.paths.length
                  ? label(e.propagated.action)
                  : n.enterprise}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
export function Propagation({
  enterprise,
  select,
}: {
  enterprise: string;
  select: (s: string) => void;
}) {
  const [data, setData] = useState<Stall>(),
    [active, setActive] = useState(false),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [retry, setRetry] = useState(0);
  useEffect(() => {
    let ok = true;
    api<Stall>("propagation/simulate")
      .then((d) => ok && setData(d))
      .catch((e) => ok && setError(errorText(e)));
    return () => {
      ok = false;
    };
  }, [retry]);
  async function stall() {
    if (!data) return;
    setBusy(true);
    try {
      setData(
        await api<Stall>(
          "propagation/simulate?stalled_initiative_id=" +
            encodeURIComponent(data.root.id)
        )
      );
      setActive(true);
      setError("");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  const affected =
    data?.effects.filter(
      (e) => e.paths.length && e.enterprise === enterprise
    ) ?? [];
  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Cross-initiative propagation</h1>
          <p>
            Trace how a verified SAP migration delay travels through portfolio
            dependencies.
          </p>
        </div>
        <span className="roadmap">
          <GitFork size={16} />
          Simulated — JM v3 Roadmap
        </span>
      </div>
      {error && (
        <div role="alert" className="notice">
          {error}{" "}
          <button
            onClick={() => {
              setRetry(retry + 1);
              setError("");
            }}
          >
            Retry
          </button>
        </div>
      )}
      {data && (
        <>
          <section className="panel padded">
            <div className="section-heading graph-heading">
              <div>
                <h2>Dependency graph</h2>
                <p>
                  {data.graph.nodes.length} initiatives ·{" "}
                  {data.graph.edges.length} links · {enterprise} focus
                </p>
              </div>
              {enterprise !== "NovaTech" ? (
                <button
                  className="secondary"
                  onClick={() => select("NovaTech")}
                >
                  View SAP scenario <ArrowRight size={15} />
                </button>
              ) : (
                <button
                  className={active ? "secondary" : "primary"}
                  disabled={busy}
                  onClick={active ? () => setActive(false) : stall}
                >
                  {active ? <RotateCcw size={15} /> : <Pause size={15} />}{" "}
                  {active ? "Reset simulation" : "Stall SAP Migration"}
                </button>
              )}
            </div>
            <DependencyGraph
              data={data}
              active={active}
              enterprise={enterprise}
            />
            <div className="graph-key">
              <span>
                <i className="key-changed" />
                Action changed
              </span>
              <span>
                <i className="key-impacted" />
                Risk adjusted
              </span>
              <span>
                <i />
                Original assessment
              </span>
            </div>
          </section>
          <div className="section-heading">
            <h2>Downstream actions</h2>
            <span>
              {active
                ? data.downstream_changed + " recommendations changed"
                : "Pre-stall assessment"}
            </span>
          </div>
          <p className="chart-note">
            When SAP stalls, {data.effects.filter(e => e.direct).length} direct dependents receive updated risk
            assessments. The simulation also follows indirect links.
          </p>
          {affected.length ? (
            <div className="panel table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Initiative</th>
                    <th>Dependency</th>
                    <th>Before stall</th>
                    <th>After stall</th>
                  </tr>
                </thead>
                <tbody>
                  {affected.map((e) => (
                    <tr key={e.id}>
                      <td>{e.label}</td>
                      <td>{e.direct ? "Direct" : "Indirect"}</td>
                      <td>{label(e.independent.action)}</td>
                      <td className={active && e.changed ? "changed-text" : ""}>
                        {active ? label(e.propagated.action) : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="notice">
              {enterprise} contributes independent controls. Its initiatives
              have no downstream exposure to this stall.
            </p>
          )}
          {active && (
            <div className="notice" aria-live="polite">
              <strong>Stalled-regime gate</strong>
              {data.closed_categories.map((c) => (
                <span className="gate-transition" key={c}>
                  {label(c)}{" "}
                  <ConservationBadge status={data.gates_before[c].status} />
                  <ArrowRight size={14} />
                  <ConservationBadge status={data.gates_after[c].status} />
                </span>
              ))}
              <p>
                The new regime requires fresh verification. {data.closed_categories.length ? data.closed_categories.map(c => `${label(c)} pooled-history gate: ${data.pooled_gates_after[c].status}.`).join(" ") : "No category gate closed."}
              </p>
            </div>
          )}
        </>
      )}
    </>
  );
}
