import { useId } from "react";

const steps = [
  ["CDK Scheduler", "Booked appointment", "CDK"],
  ["Factor extraction", "Six normalized fields", "Adapter"],
  ["JM Score", "Rank eligible slots", "JM"],
  ["JM Response", "Slot and receipt", "JM"],
  ["AIVA displays slot", "Offer to customer", "CDK"],
  ["Customer confirms", "Store the booking", "CDK"],
  ["RO opened in DMS", "Match receipt to visit", "DMS"],
  ["JM Verify", "Check signed outcome", "JM"],
  ["Centroid updates", "When gate is open", "JM"],
  ["Next recommendation", "Use updated model", "JM"],
] as const;

function Flow({ vertical }: { vertical: boolean }) {
  const arrow = useId().replaceAll(":", "");
  const width = vertical ? 232 : 168,
    height = 76;
  const points = steps.map((_, i) =>
    vertical
      ? { x: 16, y: 8 + i * 104 }
      : { x: 8 + (i < 5 ? i : 9 - i) * 205, y: i < 5 ? 12 : 140 }
  );
  return (
    <svg
      className={vertical ? "flow-mobile" : "flow-wide"}
      role="img"
      aria-label="CDK scheduling, AIVA recommendation and repair-order verification flow"
      viewBox={vertical ? "0 0 264 1028" : "0 0 1004 232"}
    >
      <desc>
        A scheduler webhook carries appointment factors to JM. AIVA displays the
        ranked slot and the customer confirms. A repair-order webhook verifies
        the visit. An open gate permits an update for the next recommendation.
      </desc>
      <defs>
        <marker
          id={arrow}
          viewBox="0 0 8 8"
          refX="7"
          refY="4"
          markerWidth="6"
          markerHeight="6"
          orient="auto"
        >
          <path className="flow-arrow" d="M0 0L8 4L0 8Z" />
        </marker>
      </defs>
      {points.slice(1).map((next, i) => {
        const current = points[i],
          down = current.x === next.x,
          right = current.x < next.x;
        const x1 = down
          ? current.x + width / 2
          : current.x + (right ? width : 0);
        const x2 = down ? x1 : next.x + (right ? -3 : width + 3);
        const y1 = current.y + (down ? height : height / 2),
          y2 = down ? next.y - 3 : y1;
        return (
          <line
            key={i}
            className="flow-line"
            x1={x1}
            x2={x2}
            y1={y1}
            y2={y2}
            markerEnd={"url(#" + arrow + ")"}
          />
        );
      })}
      {steps.map(([title, detail, owner], i) => (
        <g
          key={title}
          transform={"translate(" + points[i].x + " " + points[i].y + ")"}
        >
          <rect
            className={owner === "JM" ? "flow-jm" : "flow-node"}
            width={width}
            height={height}
            rx="8"
          />
          <text className="flow-owner" x="12" y="18">
            {owner}
            {i === 0 || i === 6 ? " · webhook" : ""}
          </text>
          <text className="flow-name" x="12" y="41">
            {title}
          </text>
          <text className="flow-detail" x="12" y="61">
            {detail}
          </text>
        </g>
      ))}
    </svg>
  );
}

export function IntegrationDiagram() {
  return (
    <section className="card panel integration" aria-labelledby="how-connects">
      <h2 id="how-connects">How It Connects</h2>
      <p>One webhook in, one webhook out. No DMS replacement.</p>
      <Flow vertical={false} />
      <Flow vertical />
      <small>
        Proposed pilot flow. The scheduler supplies the appointment. The DMS
        returns the linked repair-order event.
      </small>
    </section>
  );
}
