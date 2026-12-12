import {
  ArrowRight,
  Box,
  Compass,
  Cpu,
  Leaf,
  Network,
  TrendingUp,
} from "lucide-react";
import { label, pct, type Enterprise, type Summary } from "./api";
import { CurveChart, Legend, learningLines } from "./components/Charts";
import { ConservationBadge } from "./components/ConservationBadge";
export const symbols = [Cpu, Leaf, Compass];
export function Dashboard({
  enterprises,
  summary,
  open,
}: {
  enterprises: Enterprise[];
  summary: Summary;
  open: (e: string) => void;
}) {
  const curve = summary["EX-1"],
    final = curve.series[curve.series.length - 1];
  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Portfolio dashboard</h1>
          <p>Decision performance across your transformation portfolio.</p>
        </div>
        <span className="context">
          <Box size={15} />
          {enterprises.reduce((a, e) => a + e.count, 0)} initiatives
        </span>
      </div>
      <section className="hero">
        <div className="hero-metric">
          <div className="overline">
            <TrendingUp size={16} /> Portfolio accuracy
          </div>
          <strong>{final ? pct(final.gae_mean) : "Unavailable"}</strong>
          {final && <>
          <span className="lift">
            {final.gae_mean >= final.frozen_mean ? "+" : ""}{((final.gae_mean - final.frozen_mean) * 100).toFixed(1)} pp vs.
            frozen policy
          </span>
          <p>
            Held-out accuracy after {final.decisions} training decisions,
            averaged across {curve.seeds} seeds.
          </p></>}
        </div>
        <div className="hero-chart">
          <div className="chart-head">
            <h3>Learning curve</h3>
            <Legend lines={learningLines} />
          </div>
          <CurveChart compact data={curve.series} lines={learningLines} />

        </div>
      </section>
      <div className="section-heading">
        <h2>Enterprises</h2>
        <span>Select a portfolio to score an initiative</span>
      </div>
      <div className="cards">
        {enterprises.map((e, i) => {
          const Icon = symbols[i] || Box;
          const openCount = Object.values(e.gate_status).filter(
            (s) => s === "OPEN"
          ).length;
          return (
            <article className={"panel enterprise palette-" + i} key={e.name}>
              <div className="enterprise-top">
                <span className="org-icon">
                  <Icon size={23} />
                </span>
                <button
                  className="icon-button"
                  aria-label={"Open " + e.name + " portfolio"}
                  onClick={() => open(e.name)}
                >
                  <ArrowRight size={18} />
                </button>
              </div>
              <h3>
                <button className="name-button" onClick={() => open(e.name)}>
                  {e.name}
                </button>
              </h3>
              <p className="quiet">{e.count} initiatives</p>
              <dl className="card-metrics">
                <div>
                  <dt>Held-out accuracy</dt>
                  <dd>{pct(e.accuracy)}</dd>
                </div>
                <div title={e.gate_source}>
                  <dt>Conservation gates</dt>
                  <dd>
                    {openCount} open{" "}
                    <small>
                      / {Object.keys(e.gate_status).length - openCount} closed
                    </small>
                  </dd>
                </div>
              </dl>
              <div className="factor-line">
                <span>Top factor</span>
                <b>{label(e.top_factor)}</b>
              </div>
              <div
                className="tango"
                title={
                  e.tango.initiative + " · " + e.tango.mode + " confidence"
                }
              >
                <div>
                  <Network size={14} /> Tango preview
                </div>
                <span>
                  JM confidence <b>{pct(e.tango.confidence, 0)}</b>
                </span>
                <ConservationBadge status={e.tango.gate} />
              </div>
            </article>
          );
        })}
      </div>
    </>
  );
}
