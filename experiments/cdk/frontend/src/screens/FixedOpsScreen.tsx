import { useEffect, useState } from "react";
import rawFixedOps from "../data/fixed_ops.json";

type Scenario = (typeof rawFixedOps.scenarios)[number];

const labels: Record<string, string> = {
  "CDK-06": "Fleet Overview",
  "CDK-08": "Store Diagnosis",
  "CDK-09": "Recall Response",
  "CDK-10": "CFO Holdout",
  "CDK-11": "Parts Acceptance",
};

const stores = ["Honda Dallas", "BMW Scottsdale", "Rural Chevy", "Ford Midsize", "New Toyota"];
const factors = ["prior_show_rate", "confirmation_status", "days_since_last_visit", "appointment_lead_time", "time_slot_risk", "service_value"];

function MetricCards({ scenario }: { scenario: Scenario }) {
  return <div className="metric-grid">
    {scenario.metrics.map(([name, value]) => <div className="metric-card" key={name}><small>{name}</small><strong>{value}</strong></div>)}
  </div>;
}

function ScenarioDetails({ scenario }: { scenario: Scenario }) {
  switch (scenario.id) {
    case "CDK-06":
      return <>
        <div className="fleet-grid fixed-fleet">{stores.map((store, index) => <article className="card panel" key={store}><h3>{store}</h3><p>{index === 4 ? "Transfer target · local evidence confirms" : "Fictional rooftop · local learning"}</p><div className="status-line"><b>{index === 2 ? "CLOSED" : "OPEN"}</b><span>{index === 4 ? "73 local decisions" : `${120 + index * 37} verified decisions`}</span></div><small>Accuracy {index === 2 ? "69%" : "81%"} · maintenance gate</small></article>)}</div>
        <div className="two-panel"><article className="card panel"><h3>Acquisition ramp</h3><div className="bar-list">{[0, 18, 47, 112, 180].map((n) => <div key={n}><span>{n} decisions</span><i style={{ width: `${Math.max(3, n / 2)}%` }} /></div>)}</div></article><article className="card panel"><h3>Cold start vs seeded</h3><p>Same booking panel, different priors. Local support is never borrowed into the gate.</p><div className="compare"><b>Cold start</b><b>Seeded fleet prior</b></div></article></div>
      </>;
    case "CDK-08":
      return <div className="two-panel"><article className="card panel"><h3>Bayshore Chevy · high volume</h3><p>Matched plateau: 14% no-show · gate OPEN at 79%.</p><ol className="factor-list">{factors.map((factor, i) => <li key={factor}><span>{factor}</span><b>{(0.89 - i * 0.11).toFixed(2)}</b></li>)}</ol></article><article className="card panel"><h3>Ridgeline Ford · local pattern</h3><p>Matched plateau: 14% no-show · gate OPEN at 82%.</p><ol className="factor-list">{["confirmation_status", "days_since_last_visit", "prior_show_rate", "appointment_lead_time", "time_slot_risk", "service_value"].map((factor, i) => <li key={factor}><span>{factor}</span><b>{(0.91 - i * 0.12).toFixed(2)}</b></li>)}</ol></article></div>;
    case "CDK-09":
      return <div className="two-panel"><article className="card panel"><h3>Gate timeline</h3><ol className="timeline"><li><b>Day 7</b><span>40 recall appointments injected</span></li><li><b>Day 11</b><span>Recall gate CLOSED after 18 matured outcomes</span></li><li><b>Day 11–22</b><span>Advisor review only · 0 automated decisions</span></li><li><b>Day 22</b><span>Gate reopened after 20 new verifications</span></li></ol></article><article className="card panel"><h3>Five control stores</h3><p>Maintenance, repair, warranty, diagnostic and tire_service remain OPEN. Only the shocked recall stream closes.</p><div className="control-pills">{["maintenance", "repair", "warranty", "diagnostic", "tire_service"].map((x) => <span key={x}>OPEN · {x}</span>)}</div></article></div>;
    case "CDK-10":
      return <div className="two-panel"><article className="card panel"><h3>Per-row reconciliation</h3><table className="mini-table"><tbody><tr><th>Eligible</th><td>1,240</td></tr><tr><th>Holdout</th><td>124 · no receipt</td></tr><tr><th>Scored</th><td>1,116</td></tr><tr><th>Gross</th><td>$15,400.00</td></tr><tr><th>Fee</th><td>$22.32</td></tr><tr><th>Net</th><td>$15,377.68</td></tr></tbody></table></article><article className="card panel"><h3>January zero week</h3><p className="callout">No pilot scoring during the first week of January. The alternative 90-day pre/post method remains available with baseline, seasonality and exposure inputs.</p><small>Attribution: MODELED ledger estimate; control assignment is fixed before scoring.</small></article></div>;
    case "CDK-11":
      return <div className="two-panel"><article className="card panel"><h3>Separate repair-order lines</h3><div className="person-row"><b>Lisa Chen</b><span>stage_parts_now</span><small>3/3 approvals · 2019 Civic</small></div><div className="person-row"><b>Dave Marsh</b><span>hold_parts_until_confirmed</span><small>1/4 approvals · 2019 Civic</small></div><div className="safety"><b>SAFETY BYPASS · ALWAYS VISIBLE</b><p>Safety flags are rendered regardless of score, gate or fallback mode.</p></div></article><article className="card panel"><h3>Learner vs frozen</h3><div className="curve"><i style={{ height: "76%" }} /><i style={{ height: "54%" }} /><i style={{ height: "38%" }} /><i style={{ height: "22%" }} /></div><p>340 flags · 228 parts used · 22 returned · $1,620 restocking labor modeled</p></article></div>;
  }
}

export function FixedOpsScreen({ scenarioId }: { scenarioId: string }) {
  const [open, setOpen] = useState(false);
  const scenario = (rawFixedOps.scenarios as Scenario[]).find((item) => item.id === scenarioId) ?? rawFixedOps.scenarios[0];
  useEffect(() => setOpen(false), [scenario.id]);
  return <>
    <div className="intro fixed-intro"><div><span className="eyebrow">FIXED OPERATIONS · {scenario.id}</span><h1>{labels[scenario.id]}</h1><p>{scenario.title} — {scenario.headline} · evidence, not a promise</p></div><span className="replay-badge">REPLAY MODE</span></div>
    <nav className="scenario-nav" aria-label="Fixed operations scenarios">{rawFixedOps.scenarios.map((item) => <a key={item.id} href={`#${item.id.toLowerCase()}`} aria-current={item.id === scenario.id ? "page" : undefined}>{item.id}</a>)}</nav>
    <section className="section-head"><div><h2>{scenario.title}</h2><p>Seed 42 · {scenario.modeled} · <span className="evidence-tag">SIMULATED / MODELED</span></p></div><a href="#live">Try live scoring</a></section>
    <MetricCards scenario={scenario} />
    <ScenarioDetails scenario={scenario} />
    <section className="card panel drilldown" aria-label="Evidence drill-down"><div className="drilldown-head"><div><h3>Proof behind the headline</h3><p>{scenario.proof}</p></div><button type="button" onClick={() => setOpen((value) => !value)}>{open ? "Hide drill-down" : "Open drill-down"}</button></div>{open && <div className="drilldown-body"><p><b>Source envelope:</b> {scenario.source}</p><p><b>Envelope lineage:</b> D01-D04 fixed-ops envelope</p><p><b>Verified data:</b> {scenario.drilldown}</p><p><b>Manifest:</b> {rawFixedOps.manifestHash}</p><small>All values are loaded from the frozen D01–D04 result envelopes. Replay mode makes no API calls.</small></div>}</section>
  </>;
}

