import { dealers, evidence, meta, number, value } from "../data";
import { DealerCard } from "../components/DealerCard";
export function FleetScreen() {
  const service = evidence["EX-1"];
  const rate = service.metrics[0];
  return (
    <>
      <div className="intro">
        <h1>
          Five Fictional Dealerships. <span>One Question Per Store.</span>
        </h1>
        <p>
          Each store has different volume, mix, and no-show patterns. JM learns
          each one independently.
        </p>
      </div>
      <section className="overview-strip" aria-label="Fleet service summary">
        <div>
          <span>Service appointments</span>
          <b>{service.seeds.length ? number(service.volume) : "Unavailable"}</b>
          <small>Across all scenario seeds</small>
        </div>
        <div>
          <span>Learning show rate</span>
          <b>{value(rate.learning.mean, "%")}</b>
          <small>Fleet seed average</small>
        </div>
        <div>
          <span>Control show rate</span>
          <b>{value(rate.control.mean, "%")}</b>
          <small>Frozen scheduling policy</small>
        </div>
        <div>
          <span>Scenario seeds</span>
          <b>{meta.seeds.join(" / ") || "Unavailable"}</b>
          <small>Paired opportunities</small>
        </div>
      </section>
      <section>
        <div className="section-head">
          <h2>Rooftop comparisons</h2>
          <p>Seed mean ± sample SD</p>
        </div>
        <div className="fleet-grid">
          {dealers.map((d) => (
            <DealerCard key={d.id} dealer={d} />
          ))}
        </div>
      </section>
    </>
  );
}
