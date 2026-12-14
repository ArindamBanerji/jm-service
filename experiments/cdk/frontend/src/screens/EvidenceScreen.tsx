import { asset, evidence, number } from "../data";
import { PricingCard } from "../components/PricingCard";
import { ChartImage } from "../components/ChartImage";
import { MetricRow } from "../components/MetricRow";
import { ResultTable } from "../components/ResultTable";
import rawFixedOps from "../data/fixed_ops.json";

const questions = [
  [
    "Appointment scheduling",
    "Does JM improve show rates?",
    "All offered appointments through attendance follow-up.",
    "Demand and attendance are simulated. A scheduling pilot would need observed attendance.",
  ],
  [
    "Parts inventory",
    "What about parts dead stock?",
    "Final 90 inventory days after 275 warm-up days.",
    "Four synthetic parts categories at $1 per unit make dead stock an insensitive measure here.",
  ],
  [
    "Vehicle pricing",
    "Can appraisers agree on price?",
    "Matched appraisal triples for dispersion. Sold appraisals for absolute error, with 90-day censoring.",
    "The fixed middle-band control gives identical appraisals within each matched triple.",
  ],
  [
    "CRM lead conversion",
    "Does CRM follow-up improve close rates?",
    "Sales within 30 days of an eligible lead.",
    "Synthetic lead sources and response behavior limit generalization.",
  ],
  [
    "Fixed-operations fan-out",
    "When a customer declines a brake job, do parts and dispatch learn from the same ‘no’?",
    "Final 20% of repair orders held out in chronological order. Metrics compare fan-out with frozen policies.",
    "Three synthetic decisions share a repair order. Routing an outcome does not guarantee a downstream gain.",
  ],
  [
    "Fleet transfer",
    "How fast does a new store catch up?",
    "Same held-out target panel at each 50-decision checkpoint.",
    "Three paired seeds give inconclusive evidence. The mismatched-source comparison is available on Fleet transfer.",
  ],
  [
    "Recall outreach",
    "Can recall outreach improve completion?",
    "Bookings and remedy completions within 60 days per contacted vehicle.",
    "Mandatory notices are constant. The experiment varies the supplemental contact channel.",
  ],
  [
    "Holiday recovery",
    "What happens over holidays?",
    "Recovery requires three consecutive 50-decision windows within five points of pre-break accuracy.",
    "Full-period show rates describe attendance. Recovery time requires enough follow-up after each break.",
  ],
];
const context = [
  "Honda Dallas and its four peers compare attended appointments under two slot policies.",
  "Rural Chevy and higher-volume stores compare fill rates and stranded inventory.",
  "BMW Scottsdale and its peers send matched vehicles to three synthetic appraisers.",
  "Ford Midsize and its peers compare the outreach policy with frozen follow-up.",
  "At Ford Midsize a shared repair order routes the event to upsell, dispatch and parts. A decline alone supplies no successful alternative. Check the held-out match rate for each team.",
  "Four existing rooftops contribute their centroids to New Toyota. Local feedback determines gate opening.",
  "Honda Dallas and its peers keep mandatory notices fixed and vary supplemental outreach.",
  "BMW Scottsdale and its peers compare a continuing policy with a fresh prior after a break.",
];
const ledgerFaq = [
  ["Holdout accountability", "How do you know the scored customer would not have shown anyway?", "The 10% unscored holdout is the baseline. Its no-show rate is compared with the 1,116 scored decisions.", "Both populations and all dollar figures are MODELED on seed-42 fixtures."],
  ["RO traceability", "Can the CFO follow a dollar to a repair order?", "Each scored receipt carries its outcome, RO number, attributed amount and attribution method. The ledger keeps gross recovery separate from the $0.02 scoring cost.", "A modeled ledger demonstrates the accounting path. It is not a measured dealer result."],
  ["Accountable zero", "What happens when a gate is closed?", "The category produces a zero-dollar week and no scoring cost while automation is paused. The zero stays visible alongside open-category recovery.", "Gate closure and weekly economics are simulated for the demo."],
];
export function EvidenceScreen() {
  return (
    <>
      <div className="intro">
        <h1>Evidence &amp; Methodology</h1>
        <p>Every claim links to an experiment, evidence window, and caveat</p>
      </div>
      <section aria-label="Experiment questions" className="faq">
        {questions.map(([name, question, window, caveat], i) => {
          const id = "EX-" + (i + 1),
            data = evidence[id];
          const columns =
            i === 7
              ? ["Continued", "Fresh prior"]
              : i === 5
              ? ["Transfer", "Cold start"]
              : i === 4
              ? ["Fan-out", "Frozen"]
              : ["Learning", "Control"];
          const missing =
            data.seeds.length !== 3 ||
            data.metrics.some(
              (metric) =>
                metric.learning.n !== data.seeds.length ||
                metric.control.n !== data.seeds.length
            );
          return (
            <details
              key={id}
              className="card evidence-entry"
              open={i === 0 || i === 4}
            >
              <summary>
                <span className="experiment">{id}</span>
                <span>
                  <small>{name}</small>
                  <strong>{question}</strong>
                </span>
              </summary>
              <div className="evidence-body">
                <div>
                  <p>{context[i]}</p>
                  <p>
                    <b>Evidence window</b> · {window}
                  </p>
                  <p>
                    {number(data.volume)}{" "}
                    {i === 5
                      ? "source decisions and target cases"
                      : "decisions per arm"}{" "}
                    across {data.seeds.length} seeds.
                  </p>
                  {i === 5 && data.transfer.length > 0 && (
                    <p>
                      {data.transfer[0].local} local decisions and{" "}
                      {data.transfer[0].panel} held-out New Toyota cases per
                      seed.
                    </p>
                  )}
                  <ResultTable
                    label={id + " seed means"}
                    headers={["Seed mean ± SD", ...columns]}
                  >
                    {data.metrics.map((m) => (
                      <MetricRow key={m.name} metric={m} />
                    ))}
                  </ResultTable>
                  {i === 7 && (
                    <p>
                      <b>Recovery evidence</b> · {data.pairedRecoveries} of{" "}
                      {data.breaks} paired breaks yielded a recovery ratio.
                      {!data.pairedRecoveries &&
                        " Recovery time is unavailable."}
                    </p>
                  )}
                  <p>
                    <b>Caveat</b> · {caveat}
                  </p>
                  {missing && (
                    <p>
                      Incomplete evidence. Available seeds ·{" "}
                      {data.seeds.join(", ") || "none"}.
                    </p>
                  )}
                  <div className="links">
                    {data.downloads.map((d) => (
                      <span key={d.panel}>
                        <a href={asset(d.series + (import.meta.env.PROD ? ".gz" : ""))} download>
                          Download series.json{import.meta.env.PROD && ".gz"}
                          {data.downloads.length > 1 && " · " + d.panel}
                        </a>
                        {d.manifest && (
                          <a href={asset(d.manifest)} download>
                            Manifest
                          </a>
                        )}
                      </span>
                    ))}
                    {data.chart && (
                      <a
                        href={asset(data.chart)}
                        target="_blank"
                        rel="noreferrer"
                      >
                        View chart ↗
                      </a>
                    )}
                  </div>
                </div>
                <ChartImage
                  path={data.chart}
                  alt={id + " · " + name + " experiment chart"}
                />
              </div>
            </details>
          );
        })}
      </section>
      <section aria-label="CDK-10 ledger questions" className="faq ledger-faq-list">
        {ledgerFaq.map(([name, question, answer, caveat]) => <details className="card evidence-entry" key={name}>
          <summary><span className="experiment">CDK-10</span><span><small>{name}</small><strong>{question}</strong></span></summary>
          <div className="evidence-body"><div><p>{answer}</p><p><b>Caveat</b> · {caveat}</p><a href="#cdk-10">Open decision ledger ↗</a></div></div>
        </details>)}
      </section>
      <section aria-label="Capacity economics evidence" className="card panel">
        <h2>Capacity economics · modeled monthly net</h2>
        <p>Holdout no-show rate {(rawFixedOps.economics.holdoutNoShow * 100).toFixed(2)}% · scored no-show rate {(rawFixedOps.economics.scoredNoShow * 100).toFixed(2)}% · delta {rawFixedOps.economics.deltaPp.toFixed(2)} percentage points.</p>
        <table>
          <caption>Seed-42 monthly recovery after scoring cost</caption>
          <thead><tr><th>Month</th><th>Net recovery</th><th>Scored</th><th>Holdout</th><th>Evidence</th></tr></thead>
          <tbody>{rawFixedOps.economics.months.map((month) => <tr key={month.month}>
            <th scope="row">{month.month}</th><td>${month.net.toLocaleString("en-US", { minimumFractionDigits: 2 })}</td><td>{month.scored.toLocaleString()}</td><td>{month.holdout.toLocaleString()}</td><td>MODELED</td>
          </tr>)}</tbody>
        </table>
        <small data-source="artifacts/cdk/economics/result.json">Source: CDK-R04 economics ledger · simulated seed-42 fixtures.</small>
      </section>
      <section aria-label="Evidence reconciliation" className="card panel">
        <h2>Evidence reconciliation · eight proof groups</h2>
        <p>Action-label accuracy is separate from group attendance. Wilson intervals summarize attendance uncertainty.</p>
        <table>
          <thead><tr><th>Arm</th><th>Attendance</th><th>95% Wilson interval</th></tr></thead>
          <tbody>{(["learning", "frozen"] as const).map((arm) => <tr key={arm}>
            <th scope="row">{arm === "learning" ? "Learning" : "Frozen"}</th>
            <td>{(rawFixedOps.r01.attendance[arm] * 100).toFixed(2)}%</td>
            <td>{rawFixedOps.r01.confidenceIntervals[arm].map((bound) => `${(bound * 100).toFixed(2)}%`).join("–")}</td>
          </tr>)}</tbody>
        </table>
        <small data-source={rawFixedOps.r01.source}>R01 financial figure $9,075 is a modeled illustration with an attendance effect interval from −4.3 to +10.2 percentage points.</small>
      </section>
      <PricingCard />
      <p className="method-note">
        These are simulated results on fictional dealer data. A pilot with CDK
        would require access to dealer workflows and a prospective comparison.
      </p>
    </>
  );
}
