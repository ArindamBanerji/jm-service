import { useState } from "react";
import { asset } from "../data";
export function ChartImage({
  path,
  alt,
}: {
  path: string | null;
  alt: string;
}) {
  const [failed, setFailed] = useState<string | null>(null);
  return path && path !== failed ? (
    <a
      className="chart"
      href={asset(path)}
      target="_blank"
      rel="noreferrer"
      title="View full-size chart"
    >
      <img src={asset(path)} alt={alt} onError={() => setFailed(path)} />
    </a>
  ) : (
    <p>Chart unavailable for this experiment.</p>
  );
}
