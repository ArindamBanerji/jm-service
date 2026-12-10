import rawDealers from "./data/dealers.json";
import rawEvidence from "./data/evidence.json";
import rawMeta from "./data/build_meta.json";
import type { BuildMeta, Dealer, Evidence, Stats } from "./types";

export const dealers: Dealer[] = rawDealers;
export const evidence: Record<string, Evidence> = rawEvidence;
export const meta: BuildMeta = rawMeta;
export const asset = (path: string) => import.meta.env.BASE_URL + path;
export const number = (n: number) =>
  n.toLocaleString("en-US", { maximumFractionDigits: 1 });
export function value(n: number | null, unit: string): string {
  if (n === null) return "Unavailable";
  if (unit === "%") return (100 * n).toFixed(1) + "%";
  if (unit === "$") return "$" + number(n);
  return number(n);
}
export function spread(stats: Stats, unit: string) {
  return stats.sd === null ? "" : "± " + value(stats.sd, unit);
}
