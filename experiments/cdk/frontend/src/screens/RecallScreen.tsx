import rawFixedOps from "../data/fixed_ops.json";
import { evidence } from "../data";

export function RecallScreen() {
  const completion = evidence["EX-7"].metrics.find((metric) =>
    metric.name === "60-day completion"
  );
  const runs = rawFixedOps.drift.runs;
  return <section className="recall-evidence" aria-label="Recall completion and drift evidence">
    <div className="two-panel">
      <article className="card panel">
        <h2>Recall completion</h2>
        <p>60-day remedy completion across the outreach experiment.</p>
        <table>
          <thead><tr><th>Arm</th><th>Completion</th><th>Seeds</th></tr></thead>
          <tbody>
            <tr><th>Learning</th><td>{completion?.learning.mean == null ? "Unavailable" : `${(completion.learning.mean * 100).toFixed(1)}%`}</td><td>{completion?.learning.n ?? 0}</td></tr>
            <tr><th>Control</th><td>{completion?.control.mean == null ? "Unavailable" : `${(completion.control.mean * 100).toFixed(1)}%`}</td><td>{completion?.control.n ?? 0}</td></tr>
          </tbody>
        </table>
        <small>Simulated recall outreach. Completion is not a measured dealer outcome.</small>
      </article>
      <article className="card panel">
        <h2>Drift detection timeline</h2>
        <p>Three deterministic seeds show the recall category closing after the injected shift and reopening after verified recovery.</p>
        <div className="gate-table" data-source="experiments/cdk/results/CDK-09-drift.json">
          <div className="gate-row gate-heading"><span>Seed · decision</span><span>Recall gate</span><span>Window accuracy</span></div>
          {runs.flatMap((run) => run.checkpoints.map((point) => <div className="gate-row" key={`${run.seed}-${point.decision_index}`}>
            <b>{run.seed} · {point.decision_index}</b>
            <span>{point.gates.recall.state}</span>
            <span>{(point.gates.recall.accuracy * 100).toFixed(0)}%</span>
          </div>))}
        </div>
      </article>
    </div>
    <article className="card panel">
      <h2>Store gates at the end of the drift replay</h2>
      <p>Rooftop status remains tied to local evidence. The recall experiment reports category gates by seed.</p>
      <div className="control-pills">
        {rawFixedOps.storeGates.map((store) => <span key={store.store}>{store.store} · {store.state}</span>)}
      </div>
      <small>Drift source: three paired runs · seeds {runs.map((run) => run.seed).join(", ")} · 0 automated decisions while closed.</small>
    </article>
  </section>;
}
