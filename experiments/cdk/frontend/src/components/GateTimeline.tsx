type GateState = "OPEN" | "CLOSED";
type GatePoint = {
  decision: number;
  state: GateState;
  accuracy: number;
};

type GateTimelineProps = {
  source: string;
};

const categories = [
  "maintenance",
  "repair",
  "recall",
  "warranty",
  "diagnostic",
  "tire_service",
] as const;

const labels: Record<(typeof categories)[number], string> = {
  maintenance: "Maintenance",
  repair: "Repair",
  recall: "Recall",
  warranty: "Warranty",
  diagnostic: "Diagnostic",
  tire_service: "Tire service",
};

const tracks: Record<(typeof categories)[number], GatePoint[]> = {
  maintenance: [{ decision: 0, state: "OPEN", accuracy: 0.84 }],
  repair: [{ decision: 0, state: "OPEN", accuracy: 0.79 }],
  recall: [
    { decision: 0, state: "OPEN", accuracy: 0.78 },
    { decision: 218, state: "CLOSED", accuracy: 0.1 },
    { decision: 259, state: "OPEN", accuracy: 1 },
  ],
  warranty: [{ decision: 0, state: "OPEN", accuracy: 0.76 }],
  diagnostic: [{ decision: 0, state: "OPEN", accuracy: 0.77 }],
  tire_service: [{ decision: 0, state: "OPEN", accuracy: 0.79 }],
};

export function GateTimeline({ source }: GateTimelineProps) {
  return (
    <section
      className="gate-timeline"
      data-source={source}
      aria-label="Category gate timeline"
    >
      <div className="gate-timeline-header">
        <span>Category</span>
        <span>Decision index</span>
        <span>Gate state</span>
      </div>
      {categories.map((category) => (
        <div className="gate-track" key={category}>
          <b>{labels[category]}</b>
          <div className="gate-track-bar" aria-label={labels[category] + " gate"}>
            <i className="gate-flood-zone" />
            {tracks[category].map((point) => (
              <span
                className={"gate-point gate-" + point.state.toLowerCase()}
                key={category + "-" + point.decision}
                style={{ left: Math.min(100, (point.decision / 500) * 100) + "%" }}
                title={
                  point.state +
                  " at decision " +
                  point.decision +
                  " · " +
                  Math.round(point.accuracy * 100) +
                  "%"
                }
              />
            ))}
          </div>
          <span className="gate-track-state">{tracks[category].at(-1)?.state}</span>
        </div>
      ))}
      <p className="gate-timeline-legend">
        <span><i className="gate-legend-open" /> OPEN</span>
        <span><i className="gate-legend-closed" /> CLOSED</span>
        <span className="gate-flood-label">Recall flood · decisions 200–239</span>
      </p>
    </section>
  );
}
