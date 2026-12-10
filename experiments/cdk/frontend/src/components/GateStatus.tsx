import type { Gates } from "../types";
export function GateStatus({ counts }: { counts: Gates }) {
  return (
    <span className="gates">
      {counts.open ? (
        <span className="gate open">OPEN {counts.open}</span>
      ) : null}
      {counts.closed ? (
        <span className="gate closed">CLOSED {counts.closed}</span>
      ) : null}
      {!counts.open && !counts.closed && (
        <span className="muted">Unreported</span>
      )}
    </span>
  );
}
