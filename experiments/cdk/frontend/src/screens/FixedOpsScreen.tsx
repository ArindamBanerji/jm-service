import { useEffect, useState } from "react";
import rawFixedOps from "../data/fixed_ops.json";

type Scenario = (typeof rawFixedOps.scenarios)[number];
type Ranking = readonly [string, number];
type CurvePoint = readonly [number, number, number];

const labels: Record<string, string> = {
  "CDK-06": "Fleet Overview",
  "CDK-08": "Store Diagnosis",
  "CDK-09": "Recall Response",
  "CDK-10": "CFO Holdout",
  "CDK-11": "Parts Acceptance",
};

const navLabels: Record<string, string> = {
  "CDK-06": "Fleet",
  "CDK-08": "Diagnosis",
  "CDK-09": "Recall",
  "CDK-10": "Ledger",
  "CDK-11": "Parts",
};

const displayNames: Record<string, string> = {
  stage_parts_now: "Stage parts now",
  hold_parts_until_confirmed: "Hold parts until confirmed",
  appointment_lead_time: "Appointment lead time",
  confirmation_status: "Confirmation status",
  days_since_last_visit: "Days since last visit",
  prior_show_rate: "Prior show rate",
  time_slot_risk: "Time slot risk",
  service_value: "Service value",
  leave_alone: "Leave alone",
  extra_confirm: "Extra confirm",
  offer_better_slot: "Offer better slot",
  hold_backfill: "Hold backfill",
  flag_advisor: "Flag advisor",
  present_first: "Present first",
  present_with_context: "Present with context",
  tire_service: "Tire service",
};
const displayPattern = new RegExp(`\\b(${Object.keys(displayNames).join("|")})\\b`, "g");
const stores = ["Honda Dallas", "BMW Scottsdale", "Rural Chevy", "Ford Midsize", "New Toyota"];

function displayText(value: string): string {
  return value.replace(displayPattern, (identifier) => displayNames[identifier] ?? identifier);
}

function MetricCards({ scenario }: { scenario: Scenario }) {
  return <div className="metric-grid">
    {scenario.metrics.map(([name, value]) => <div className="metric-card" data-source={`${scenario.source}#catalog`} key={name}>
      <small>{displayText(name)}</small><strong>{displayText(value)}</strong>
    </div>)}
  </div>;
}

function RankingList({ ranking, source }: { ranking: Ranking[]; source: string }) {
  return <ol className="factor-list">
    {ranking.map(([factor, strength]) => <li data-source={source} key={factor}><span>{displayText(factor)}</span><b>{strength.toFixed(3)}</b></li>)}
  </ol>;
}

function LearnerFrozenChart({ points, source }: { points: CurvePoint[]; source: string }) {
  return <figure className="curve-chart">
    <div className="curve" role="img" aria-label="Learner and frozen-prior accuracy by checkpoint">
      {points.map(([decisions, learner, frozen]) => <div className="curve-group" data-source={source} key={decisions}>
        <div className="curve-bars">
          <div className="curve-bar learner-bar" style={{ height: `${Math.max(8, learner * 100)}%` }}>
            <span>{Math.round(learner * 100)}%</span><i />
          </div>
          <div className="curve-bar frozen-bar" style={{ height: `${Math.max(8, frozen * 100)}%` }}>
            <span>{Math.round(frozen * 100)}%</span><i />
          </div>
        </div>
        <b>{decisions}</b>
      </div>)}
    </div>
    <div className="curve-legend" aria-label="Chart legend"><span><i className="legend-learner" />Learner</span><span><i className="legend-frozen" />Frozen prior</span></div>
    <figcaption className="curve-caption">Preparation accuracy improves as the scorer learns approval patterns</figcaption>
  </figure>;
}

function ScenarioDetails({ scenario }: { scenario: Scenario }) {
  switch (scenario.id) {
    case "CDK-06":
      return <>
        <div className="fleet-grid fixed-fleet">{stores.map((store, index) => <article className="card panel" data-source={`${scenario.source}#measured.store_profile[${index}]`} key={store}>
          <h3>{store}</h3>
          <p>{index === 4 ? "Transfer target · local evidence confirms" : "Fictional rooftop · local learning"}</p>
          <div className="status-line"><b>{scenario.storeGates[index]}</b><span>{scenario.storeVerifiedCounts[index]} verified decisions</span></div>
          <small>Accuracy {scenario.storeAccuracies[index]}% · maintenance gate</small>
        </article>)}</div>
        <div className="two-panel"><article className="card panel"><h3>Acquisition ramp</h3><div className="bar-list">{scenario.rampDecisions.map((n, index) => <div data-source={scenario.resultSource} key={n}><span>{n} decisions · {scenario.rampOpenCounts[index]} OPEN gates</span><i style={{ width: `${Math.max(3, ((n / Math.max(...scenario.rampDecisions)) * 100))}%` }} /></div>)}</div></article><article className="card panel"><h3>Cold start vs seeded</h3><p>Same booking panel, different priors. Local support is never borrowed into the gate.</p><div className="compare"><b>Cold start</b><b>Seeded fleet prior</b></div></article></div>
      </>;
    case "CDK-08": {
      const rankings = scenario.factorRankings as { bayshore: Ranking[]; ridgeline: Ranking[] };
      return <div className="two-panel"><article className="card panel"><h3>Bayshore Chevy · high volume</h3><p data-source={`${scenario.source}#catalog.plateau`}>Matched plateau: {scenario.metrics[0][1].replace("OPEN · ", "")} no-show · gate {scenario.metrics[0][1]}.</p><RankingList ranking={rankings.bayshore} source={scenario.resultSource} /></article><article className="card panel"><h3>Ridgeline Ford · local pattern</h3><p data-source={`${scenario.source}#catalog.plateau`}>Matched plateau: {scenario.metrics[0][1].replace("OPEN · ", "")} no-show · gate {scenario.metrics[1][1]}.</p><RankingList ranking={rankings.ridgeline} source={scenario.resultSource} /></article></div>;
    }
    case "CDK-09":
      return <div className="two-panel"><article className="card panel"><h3>Gate timeline</h3><ol className="timeline">{scenario.timeline!.map((event) => <li data-source={scenario.resultSource} key={`${event.day}-${event.label}`}><b>Day {event.day}</b><span>{event.label}</span></li>)}</ol></article><article className="card panel"><h3>Five control stores</h3><p>Maintenance, repair, warranty, diagnostic and {displayText("tire_service")} remain OPEN. Only the shocked recall stream closes.</p><div className="control-pills">{scenario.controlCategories!.map((x) => <span data-source={`${scenario.source}#measured.tracks`} key={x}>OPEN · {displayText(x)}</span>)}</div></article></div>;
    case "CDK-10":
      { const ledger = scenario.ledgerSummary!; const dollars = (cents: number) => `$${(cents / 100).toLocaleString("en-US", { minimumFractionDigits: 2 })}`; return <div className="two-panel"><article className="card panel"><h3>Per-row reconciliation</h3><table className="mini-table" data-source={scenario.resultSource}><tbody><tr><th>Eligible</th><td>{ledger.eligible.toLocaleString()}</td></tr><tr><th>Holdout</th><td>{ledger.holdout} · no receipt</td></tr><tr><th>Scored</th><td>{ledger.scored.toLocaleString()}</td></tr><tr><th>Recovered equivalents</th><td>{ledger.recovered}</td></tr><tr><th>Estimated incremental gross</th><td>{dollars(ledger.grossCents)}</td></tr><tr><th>Allocation fee</th><td>{dollars(ledger.feeCents)} <small>{ledger.feePerDecision}</small></td></tr><tr><th>Allocated incremental net</th><td>{dollars(ledger.netCents)}</td></tr></tbody></table></article><article className="card panel"><h3>January zero week</h3><p className="callout">No pilot scoring during the first week of January. The alternative 90-day pre/post method remains available with baseline, seasonality and exposure inputs.</p><small>Observed completed-RO revenue is separate. The $9,075 figure is a MODELED ILLUSTRATION; its 95% attendance-effect envelope is −4.3 to +10.2 percentage points and spans zero.</small></article></div>; }
    case "CDK-11": {
      const points = scenario.learnerFrozen as CurvePoint[];
      const shelf = scenario.shelf!;
      const customerMetric = (name: string) => scenario.metrics.find(([label]) => label === name)?.[1] ?? "";
      const lisa = customerMetric("Lisa Chen").split(" · ");
      const dave = customerMetric("Dave Marsh").split(" · ");
      return <div className="two-panel"><article className="card panel"><h3>Separate repair-order lines</h3><div className="person-row" data-source={`${scenario.source}#measured.aliases`}><b>Lisa Chen</b><span>{displayText(lisa[0] ?? "")}</span><small>{lisa[1] ?? ""} · 2019 Civic</small></div><div className="person-row" data-source={`${scenario.source}#measured.aliases`}><b>Dave Marsh</b><span>{displayText(dave[0] ?? "")}</span><small>{dave[1] ?? ""} · 2019 Civic</small></div><div className="safety"><b>SAFETY BYPASS · ALWAYS VISIBLE</b><p>Safety flags are rendered regardless of score, gate or fallback mode.</p></div></article><article className="card panel"><h3>Learner vs frozen</h3><LearnerFrozenChart points={points} source={scenario.resultSource} /><p data-source={`${scenario.source}#measured.parts_used`}>{shelf.flags} flags · {shelf.used} used · {shelf.held} held/pending · {shelf.returned} returned · ${(shelf.restockingLaborCents / 100).toLocaleString("en-US", { maximumFractionDigits: 0 })} restocking labor modeled</p></article></div>;
    }
  }
}

export function FixedOpsScreen({ scenarioId }: { scenarioId: string }) {
  const [open, setOpen] = useState(false);
  const scenario = (rawFixedOps.scenarios as Scenario[]).find((item) => item.id === scenarioId) ?? rawFixedOps.scenarios[0];
  useEffect(() => setOpen(false), [scenario.id]);
  const subtitle = scenario.id === "CDK-06" ? `${scenario.title} — ${scenario.headline} · evidence, not a promise` : `${scenario.title} — ${scenario.headline}`;
  return <>
    <div className="intro fixed-intro"><div><span className="eyebrow">FIXED OPERATIONS · {scenario.id}</span><h1>{labels[scenario.id]}</h1><p>{subtitle}</p></div><span className="replay-badge">REPLAY MODE</span></div>
    <nav className="scenario-nav" aria-label="Fixed operations scenarios">{rawFixedOps.scenarios.map((item) => <a key={item.id} href={`#${item.id.toLowerCase()}`} aria-current={item.id === scenario.id ? "page" : undefined}>{navLabels[item.id]}</a>)}</nav>
    <section className="section-head"><div><h2>{scenario.title}</h2><p>Seed 42 · {displayText(scenario.modeled)} · <span className="evidence-tag">SIMULATED / MODELED</span></p><small data-source={rawFixedOps.policy.source}>Gate threshold {rawFixedOps.policy.threshold * 100}% · minimum {rawFixedOps.policy.minimum} verified outcomes</small></div><a href="#live">Try live scoring</a></section>
    <MetricCards scenario={scenario} />
    <ScenarioDetails scenario={scenario} />
    <section className="card panel drilldown" aria-label="Evidence drill-down"><div className="drilldown-head"><div><h3>Proof behind the headline</h3><p>{scenario.proof}</p></div><button type="button" onClick={() => setOpen((value) => !value)}>{open ? "Hide drill-down" : "Open drill-down"}</button></div>{open && <div className="drilldown-body"><p><b>Source envelope:</b> {scenario.source}</p><p><b>Envelope lineage:</b> D01-D04 fixed-ops envelope</p><p><b>Verified data:</b> {scenario.drilldown}</p><p><b>Manifest:</b> {rawFixedOps.manifestHash}</p><small>All values are loaded from the frozen D01–D04 result envelopes. Replay mode makes no API calls.</small></div>}</section>
  </>;
}
