import { evidence, value } from "../data";
import { ChartImage } from "../components/ChartImage";
import { ResultTable } from "../components/ResultTable";
import type { TransferArm, TransferRun } from "../types";

const indicators: { key: keyof TransferArm; label: string; unit: string }[] = [
  { key: "initial", label: "Initial accuracy", unit: "%" },
  { key: "final", label: "Final accuracy", unit: "%" },
  { key: "opening", label: "Decisions to first OPEN", unit: "" },
];
const arms = ["transferred", "cold", "mismatched"] as const;
function average(
  runs: TransferRun[],
  arm: typeof arms[number],
  key: keyof TransferArm
) {
  const values = runs.map((r) => r.arms[arm]?.[key]);
  if (!values.length || values.some((n) => n == null)) return null;
  return values.reduce<number>((sum, n) => sum + (n ?? 0), 0) / values.length;
}
export function TransferScreen() {
  const data = evidence["EX-6"];
  const runs = data.transfer;
  const firstGate = runs.find((run) => run.seed === 21)?.arms.transferred
    .opening;
  const available = arms.filter((arm) => runs.some((run) => run.arms[arm]));
  const headers = available.map(
    (arm) =>
      ({
        transferred: "Transfer",
        cold: "Cold start",
        mismatched: "Mismatched",
      }[arm])
  );
  return (
    <>
      <div className="intro">
        <h1>
          Day 1 Readiness <span>— Not Starting from Zero</span>
        </h1>
        <p>
          When CDK onboards a new rooftop, the local attendance history starts
          empty. JM can seed its first slot recommendation with patterns learned
          across the dealer group.
        </p>
      </div>
      <div className="two-panel">
        <section className="card panel">
          <h2>New Toyota learning curve</h2>
          <p>
            {firstGate != null && (
              <>
                On seed 21, New Toyota’s first conservation gate opened after{" "}
                {firstGate} local decisions.{" "}
              </>
            )}
            Four source dealerships supply the day-one prior. Local verified
            appointments determine when a category earns autonomy. All arms use
            the same local decision axis and fixed evaluation panel.
          </p>
          <ChartImage
            path={data.chart}
            alt="Held-out New Toyota accuracy by local decision count for transferred, cold-start and mismatched priors"
          />
        </section>
        <section className="card panel">
          <h2>Matched-panel results</h2>
          <p>Mean across {runs.length} paired scenario seeds.</p>
          <ResultTable
            label="Transfer and cold-start control"
            headers={["Measure", ...headers]}
          >
            {indicators.map((m) => (
              <tr key={m.key}>
                <th scope="row">{m.label}</th>
                {available.map((a) => (
                  <td key={a}>{value(average(runs, a, m.key), m.unit)}</td>
                ))}
              </tr>
            ))}
          </ResultTable>
          <p>
            Transfer prior = unweighted mean of four source dealers’ centroids.
            Cold start = uniform priors. Both receive identical New Toyota
            feedback opportunities.
          </p>
          <p>The mismatched prior replaces the Rural Chevy source cohort.</p>
        </section>
      </div>
      <aside className="finding">
        <strong>Inconclusive</strong>
        <p>
          {runs.length === 3 &&
          runs.every(
            (r) =>
              r.arms.transferred.opening !== null &&
              r.arms.transferred.opening === r.arms.cold.opening
          )
            ? "All three seeds reached their first open gate at the same local decision count under transfer and cold start. Day-one readiness means a group-informed starting recommendation. A measurable accuracy advantage needs more evidence."
            : "The available panel does not establish a transfer advantage."}
        </p>
      </aside>
      <section className="card panel">
        <h2>Results by seed</h2>
        <p>
          Accuracy uses the same held-out opportunities before and after local
          learning. Gate opening counts local decisions.
        </p>
        <ResultTable
          label="Per-seed results"
          headers={["Seed · measure", ...headers]}
        >
          {runs.flatMap((r) =>
            indicators.map((m) => (
              <tr key={r.seed + m.key}>
                <th scope="row">
                  {r.seed} · {m.label}
                </th>
                {available.map((a) => (
                  <td key={a}>{value(r.arms[a]?.[m.key] ?? null, m.unit)}</td>
                ))}
              </tr>
            ))
          )}
        </ResultTable>
        {!runs.length && <p>Transfer series unavailable.</p>}
      </section>
    </>
  );
}
