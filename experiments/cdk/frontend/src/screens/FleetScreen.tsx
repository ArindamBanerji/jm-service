import { dealers, evidence, meta, number, value } from "../data";
import { DealerCard } from "../components/DealerCard";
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
              <b>New Toyota transfer</b> · Four rooftops supply a starting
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
