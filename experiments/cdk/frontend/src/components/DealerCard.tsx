import { evidence, number, value } from "../data";
import type { Dealer } from "../types";
import { GateStatus } from "./GateStatus";
import { ResultTable } from "./ResultTable";
import { MetricRow } from "./MetricRow";

const stories: Record<string, string> = {
  honda_dallas:
    "Pilot question: do morning fleet express maintenance bookings miss twice as often as afternoon bookings? Review 200 verified bookings first. EX-1 measures attendance by service type. The fleet ratio remains to be measured.",
  bmw_scottsdale:
    "Does a Saturday appointment for warranty repair outperform a weekday slot? A 95% Saturday versus 71% weekday split is a pilot hypothesis. BMW’s experiment reports attendance by service type.",
  rural_chevy:
    "The service director keeps manual control for thin categories. A transmission service pilot would track its own evidence.",
  ford_midsize:
    "Brake service accepted, flush declined. In the repair-order simulation, upsell, dispatch and parts receive evidence from the same visit. Each surface still needs a supported outcome.",
  new_toyota:
    "Four source rooftops seed this new store ahead of its first appointment. The pilot can track recall campaign and body estimate bookings separately.",
};
export function DealerCard({
  dealer,
  shared,
}: {
  dealer: Dealer;
  shared: boolean;
}) {
  const service = dealer.experiments["EX-1"];
  const firstRun = evidence["EX-6"].transfer[0];
  const closed = Object.entries(service.categoryGates).filter(([, counts]) => counts.closed && counts.closed === service.volume.n && !counts.open);
  const mix = Object.entries(service.mix).sort(([a], [b]) =>
    a.localeCompare(b)
  );
  const total = mix.reduce((sum, [, n]) => sum + n, 0);
  const [learnedAttendance, controlAttendance] = service.counts;
  const seedCount = service.volume.n;
  const change = seedCount
    ? (learnedAttendance[0] - controlAttendance[0]) / seedCount
    : null;
  return (
    <article className="dealer card" aria-label={dealer.name}>
      <div className="dealer-head">
        <span className={"monogram " + dealer.id} aria-hidden="true">
          {dealer.name
            .split(" ")
            .map((w) => w[0])
            .join("")}
        </span>
        <div>
          <h3>{dealer.name}</h3>
          <p>
            {dealer.target && shared
              ? "Transfer target — held out from training"
              : dealer.target
              ? "New rooftop"
              : dealer.profile}
          </p>
        </div>
      </div>
      <p className="story">
        {dealer.target && !shared
          ? "New Toyota builds its own booking history for recall campaigns and body estimates."
          : stories[dealer.id]}
        {dealer.target && shared && firstRun?.arms.transferred.opening != null &&
          ` The first category gate opened after ${firstRun.arms.transferred.opening} local decisions on seed ${firstRun.seed}.`}
        {dealer.id === "rural_chevy" && closed.length > 0 &&
          ` Closed across ${service.volume.n} seeds: ${closed.map(([name]) => name.replaceAll("_", " ")).join(", ")}.`}
      </p>
      <p className="factor">
        <b>Top discriminating factor</b> ·{" "}
        {service.topFactor?.replaceAll("_", " ") ?? "Unavailable"}
        {service.separation != null && (
          <>
            {" "}
            · {service.separation.toFixed(3)} mean centroid range across slot
            actions
          </>
        )}
      </p>
      <div className="service-line">
        <span>Appointments / seed</span>
        <strong>{value(service.volume.mean, "")}</strong>
      </div>
      <ResultTable
        label={dealer.name + " business results"}
        headers={["Surface metric", "Learning", "Control"]}
      >
        {["EX-1", "EX-2", "EX-3", "EX-4", "EX-7"].flatMap((id) =>
          dealer.experiments[id].metrics.map((m) => (
            <MetricRow key={id + m.name} metric={m} />
          ))
        )}
      </ResultTable>
      <p className="countline">
        Attended / offered · Learning {service.counts[0].map(number).join("/")}{" "}
        · Control {service.counts[1].map(number).join("/")}
      </p>
      <div className="service-mix">
        <h4>Archived EX-1 service mix</h4>
        <div className="mix">
          {mix.map(([category, n]) => (
            <span key={category}>
              {category.replaceAll("_", " ")} <b>{value(n / total, "%")}</b>
            </span>
          ))}
          {!total && "Unavailable"}
        </div>
      </div>
      <details>
        <summary>Experiment volumes & gate details</summary>
        <p>
          Final learning checkpoints. Counts cover category gates across seeds
          and appraisers.
        </p>
        <ResultTable
          label="Experiment volumes and conservation gates"
          headers={["Experiment", "Decisions / seed", "Gate states"]}
        >
          {Object.entries(dealer.experiments)
            .filter(([id]) => shared || id !== "EX-6")
            .map(([id, ex]) => (
              <tr key={id}>
                <th scope="row">{id}</th>
                <td>{value(ex.volume.mean, "")}</td>
                <td>
                  {id === "EX-5" ? (
                    Object.entries(ex.surfaceGates).map(([surface, counts]) => (
                      <div key={surface}>
                        {surface} <GateStatus counts={counts} />
                      </div>
                    ))
                  ) : (
                    <GateStatus counts={ex.gate} />
                  )}
                </td>
              </tr>
            ))}
        </ResultTable>
        <h4>Recommendation accuracy by service type</h4>
        <div className="mix">
          {Object.entries(service.accuracy).map(([name, sample]) => (
            <span key={name}>
              {name.replaceAll("_", " ")} <b>{value(sample.mean, "%")}</b>
            </span>
          ))}
        </div>
        <p>
          Factor ranking uses the final spread between slot centroids, averaged
          over observed service types and seeds. Historical synthetic
          coordinates are displayed under their pilot field aliases. A DMS pilot
          would measure these inputs directly.
        </p>
        <h4>Final service gates by category</h4>
        <div className="mix">
          {Object.entries(service.categoryGates).map(([name, states]) => (
            <span key={name}>
              {name.replaceAll("_", " ")} <GateStatus counts={states} />
            </span>
          ))}
        </div>
      </details>
      <p className="impact">
        <b>Modeled contribution in this store’s EX-1 window</b> ·{" "}
        {change === null
          ? "Unavailable"
          : number(change) +
            " additional attended jobs per seed × $200 = " +
            value(change * 200, "$")}
        .
      </p>
      <p className="countline">
        Cost per no-show avoided ·{" "}
        {change !== null && change > 0
          ? "pilot spend for a matched window ÷ " +
            number(change) +
            " incremental visits. Pilot spend is unmeasured."
          : "unavailable without a positive attendance gain and measured pilot spend."}
      </p>
      <p className="impact">
        <b>Modeled annual contribution</b> · $48K scheduling (240 extra jobs ×
        $200) + $20K CRM (10 extra sales × $2,000). Illustrative per-store
        assumptions.
      </p>
      <div className="card-bottom">
        <span>
          {shared
            ? "Service gates"
            : "Store gate · " +
              (service.gate.closed
                ? "CLOSED"
                : service.gate.open
                ? "OPEN"
                : "Unavailable")}
        </span>
        <GateStatus counts={service.gate} />
      </div>
    </article>
  );
}
