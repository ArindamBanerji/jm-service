import type { Gate } from "../api";
export function ConservationBadge({ status }: { status: Gate }) {
  return (
    <span className={"badge gate " + status.toLowerCase()}>
      <i />
      {status}
    </span>
  );
}
