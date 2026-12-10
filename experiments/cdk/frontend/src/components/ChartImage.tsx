import { asset } from "../data";
export function ChartImage({
  path,
  alt,
}: {
  path: string | null;
  alt: string;
}) {
  return path ? (
    <a
      className="chart"
      href={asset(path)}
      target="_blank"
      rel="noreferrer"
      title="View full-size chart"
    >
      <img src={asset(path)} alt={alt} />
    </a>
  ) : (
    <p>Chart unavailable for this experiment.</p>
  );
}
