import type { ReactNode } from "react";

export type EvidencePanelEntry = {
  id: string;
  question: string;
  short_answer: string;
  evidence_source: {
    experiment_id: string;
    result_envelope: string;
    result_sha256: string;
  };
  supporting_numbers: Record<string, unknown>;
  drill_down: {
    proof_group: string;
    caveat: string;
    data: Record<string, unknown>;
  };
};

function display(value: unknown): string {
  if (typeof value === "string") return value;
  if (typeof value === "number") return value.toLocaleString("en-US");
  return JSON.stringify(value);
}

export function EvidencePanel({
  entry,
  children,
}: {
  entry: EvidencePanelEntry;
  children?: ReactNode;
}) {
  return (
    <details className="card evidence-panel">
      <summary>
        <span className="experiment">{entry.id}</span>
        <span>
          <small>{entry.evidence_source.experiment_id}</small>
          <strong>{entry.question}</strong>
        </span>
      </summary>
      <div className="evidence-panel-body">
        <p>{entry.short_answer}</p>
        <dl>
          {Object.entries(entry.supporting_numbers).map(([path, value]) => (
            <div key={path}>
              <dt>{path}</dt>
              <dd>{display(value)}</dd>
            </div>
          ))}
        </dl>
        <p>
          <b>Proof</b> · {entry.drill_down.proof_group}
        </p>
        <p>
          <b>Caveat</b> · {entry.drill_down.caveat}
        </p>
        {children}
        <a href={entry.evidence_source.result_envelope} download>
          Download {entry.evidence_source.experiment_id} result
        </a>
        <small>SHA-256 · {entry.evidence_source.result_sha256}</small>
      </div>
    </details>
  );
}
