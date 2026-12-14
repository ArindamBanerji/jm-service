import { dealers, evidence, meta, number, value } from "../data";
import { DealerCard } from "../components/DealerCard";
import comparison from "../../../results/EX-6-weighted.json";
import curve from "../../../results/EX-6-weighted.png";
import resultsUrl from "../../../results/EX-6-weighted.json?url";
import rawFixedOps from "../data/fixed_ops.json";
import {
  DealerGroupToggle,
  type GroupMode,
} from "../components/DealerGroupToggle";
export function FleetScreen({
  mode,
  onChange,
}: {
  mode: GroupMode;
  onChange: (mode: GroupMode) => void;
}) {
  const shared = mode === "shared";
  const service = evidence["EX-1"];
  const rate = service.metrics[0];
  const pooled = service.pooledGates ?? [];
  const complete = pooled.length > 0 && pooled.length === meta.seeds.length;
  const groupGate = !complete
    ? "Unavailable"
    : pooled.every((g) => g.status === "OPEN")
    ? "OPEN"
    : pooled.every((g) => g.status === "CLOSED")
    ? "CLOSED"
    : "Mixed";
  const runs = evidence["EX-6"].transfer;
  const finalDifference = runs.length
    ? (runs.reduce(
        (total, run) =>
          total + run.arms.transferred.final - run.arms.cold.final,
        0
      ) *
        100) /
      runs.length
    : null;
  return (
    <>
      <div className="intro">
        <h1>
          Five Fictional Dealerships. <span>One Question Per Store.</span>
        </h1>
        <p>
          Compare local scheduling evidence and the patterns a group can share
          when opening a rooftop.
        </p>
      </div>
      <DealerGroupToggle mode={mode} onChange={onChange} />
      {shared && (
        <section className="card panel" aria-label="Acquisition transfer comparison">
          <h2>The Store You Bought on Friday · New Toyota</h2>
          <p>{comparison.gate_policy} Lines show mean held-out action accuracy.
            Shading spans the three simulated seeds.</p>
          <img src={curve} style={{maxWidth: "100%"}} alt="Group-seeded accuracy leads cold start at decisions 10, 50 and 100, with a narrowing gap." />
          <table>
            <caption>Source stores · seed 42</caption>
            <thead><tr><th>Store supplying priors</th><th>Verified decisions</th><th>Decisions to first gate open</th></tr></thead>
            <tbody>{comparison.stores.map(store => <tr key={store.store}>
              <th scope="row">{store.name}</th>
              <td>{comparison.provenance.sources.find(s => s.store === store.store)?.verified}</td>
              <td>{store.first_open ?? `Closed through ${store.decisions}`}</td>
            </tr>)}</tbody>
          </table>
          <table>
            <caption>New Toyota · decisions to first gate open</caption>
            <thead><tr><th>Target seed</th><th>Cold start</th><th>Group-seeded</th></tr></thead>
            <tbody>{comparison.runs.map(run => <tr key={run.seed}>
              <th scope="row">{run.seed}</th>
              {[run.arms.cold, run.arms.seeded].map((arm, i) =>
                <td key={i}>{arm.first_open ?? `Closed through ${arm.decisions}`}</td>)}
            </tr>)}</tbody>
          </table>
          <a href={resultsUrl} download="EX-6-weighted.json">Download CDK-06 transfer evidence</a>
        </section>
      )}
      {shared && (
        <section className="card panel" aria-label="Transfer intelligence evidence">
          <h2>Transfer intelligence · three target seeds</h2>
          <p>
            At decision 10, group-seeded New Toyota leads cold start by{" "}
            <strong>{rawFixedOps.transferIntelligence.meanAdvantagePp[1].toFixed(1)} percentage points</strong>
            . The simulated gap narrows as local evidence arrives. Local verification
            still controls every gate.
          </p>
          <table>
            <caption>Mean held-out seeded advantage by local decisions</caption>
            <thead><tr><th>Decisions</th>{rawFixedOps.transferIntelligence.checkpoints.map(point => <th key={point}>{point}</th>)}</tr></thead>
            <tbody><tr><th>Advantage</th>{rawFixedOps.transferIntelligence.meanAdvantagePp.map((gap, index) => <td key={index}>{gap.toFixed(1)} pp</td>)}</tr></tbody>
          </table>
          <p data-source="experiments/cdk/transfer/experiment.py · results/EX-6-weighted.json">
            CDK-R03 transfer experiment · {rawFixedOps.transferIntelligence.seeds.length} paired seeds. Evidence is simulated.
          </p>
        </section>
      )}
      {shared && (
        <section className="card panel" aria-label="Two store simulation evidence">
          <h2>Two store simulation · matched attendance plateau</h2>
          <p>Three follow-up seeds compare Bayshore and Ridgeline under the same 14% no-show baseline.</p>
          <table>
            <thead><tr><th>Store</th><th>Bookings</th><th>No-shows</th></tr></thead>
            <tbody>{Object.entries(rawFixedOps.r02.stores).map(([store, row]) => <tr key={store}>
              <th scope="row">{store === "bayshore" ? "Bayshore" : "Ridgeline"}</th><td>{row.bookings}</td><td>{row.no_shows}</td>
            </tr>)}</tbody>
          </table>
          <small data-source={rawFixedOps.r02.source}>CDK-R02 · seeds {rawFixedOps.r02.seeds.join(", ")} · simulated.</small>
        </section>
      )}
      <section
        className="card panel group-view"
        aria-label={
          shared ? "Shared learning view" : "Independent learning view"
        }
      >
        {shared ? (
          <>
            <h2>Fleet Conservation Gate · {groupGate}</h2>
            <p>
              {complete
                ? "Pooled evidence from 5 stores"
                : "Incomplete group evidence"}{" "}
              · Final EX-1 category windows, pooled within each seed. This
              summary describes the group view. Local gates still control each
              store.
            </p>
            <p>
              A scheduling pattern learned at Honda Dallas can inform BMW
              Scottsdale’s first recommendation. The pilot would measure its
              value against BMW’s local outcomes.
            </p>
            <p>
              <b>Earlier EX-6 comparison · equal store weights</b> · Four rooftops supply a starting
              prior.
              {finalDifference !== null && (
                <>
                  {" "}
                  Final held-out accuracy was{" "}
                  {Math.abs(finalDifference).toFixed(1)} percentage points{" "}
                  {finalDifference >= 0 ? "higher" : "lower"} than cold start on
                  average across {runs.length} seeds. The comparison is
                  inconclusive.
                </>
              )}{" "}
              <a href="#transfer">Inspect all three arms →</a>
            </p>
          </>
        ) : (
          <>
            <h2>Independent store gates</h2>
            <p>
              Each store learns independently. No cross-store transfer. Smaller
              stores take longer to reach evidence thresholds. A store shows
              CLOSED when any service category still needs manual review.
            </p>
          </>
        )}
      </section>
      {shared && (
        <section className="overview-strip" aria-label="Fleet service summary">
          <div>
            <span>Service appointments</span>
            <b>
              {service.seeds.length ? number(service.volume) : "Unavailable"}
            </b>
            <small>Across all scenario seeds</small>
          </div>
          <div>
            <span>Learning show rate</span>
            <b>{value(rate?.learning.mean ?? null, "%")}</b>
            <small>Fleet seed average</small>
          </div>
          <div>
            <span>Control show rate</span>
            <b>{value(rate?.control.mean ?? null, "%")}</b>
            <small>Frozen scheduling policy</small>
          </div>
          <div>
            <span>Scenario seeds</span>
            <b>{meta.seeds.join(" / ") || "Unavailable"}</b>
            <small>Paired opportunities</small>
          </div>
        </section>
      )}
      <section>
        <div className="section-head">
          <h2>Rooftop comparisons</h2>
          <p>Seed mean ± sample SD</p>
        </div>
        <div className="fleet-grid">
          {dealers.map((d) => (
            <DealerCard key={d.id} dealer={d} shared={shared} />
          ))}
        </div>
      </section>
    </>
  );
}
