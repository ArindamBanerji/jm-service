import { Radio } from "lucide-react";
import type { Mode } from "../api";
export function ModeBadge({ mode }: { mode: Mode }) {
  return (
    <span className={"badge mode " + mode}>
      <Radio size={13} aria-hidden="true" />
      {mode.toUpperCase()}
    </span>
  );
}
