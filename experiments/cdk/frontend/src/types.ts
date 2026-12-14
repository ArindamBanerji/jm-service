export type Stats = { mean: number | null; sd: number | null; n: number };
export type Metric = {
  name: string;
  unit: string;
  learning: Stats;
  control: Stats;
};
export type Gates = { open?: number; closed?: number };
export type DealerResult = {
  topFactor: string | null;
  separation: number | null;
  accuracy: Record<string, Stats>;
  volume: Stats;
  gate: Gates;
  surfaceGates: Record<string, Gates>;
  categoryGates: Record<string, Gates>;
  mix: Record<string, number>;
  counts: number[][];
  metrics: Metric[];
};
export type Dealer = {
  id: string;
  name: string;
  profile: string;
  target: boolean;
  experiments: Record<string, DealerResult>;
};
export type TransferArm = {
  initial: number;
  final: number;
  opening: number | null;
};
export type TransferRun = {
  seed: number;
  local: number;
  panel: number;
  arms: {
    transferred: TransferArm;
    cold: TransferArm;
    mismatched?: TransferArm;
  };
};
export type Evidence = {
  seeds: number[];
  volume: number;
  metrics: Metric[];
  transfer: TransferRun[];
  pooledGates?: {
    seed: number;
    issued: number;
    verified: number;
    status: string;
  }[];
  chart: string | null;
  downloads: { panel: string; series: string; manifest: string | null }[];
  breaks: number;
  pairedRecoveries: number;
};
export type BuildMeta = {
  version: string;
  timestamp: string;
  code_revision: string | null;
  seeds: number[];
  panels: string[];
  hashes: Record<string, { actual: string | null; expected: string }>;
  manifest_hashes: Record<string, string>;
};
// Archived manifests and series retain the producer's additional experiment-specific fields.
export type Manifest = {
  seeds: number[];
  outputs: Record<string, string>;
  code: Record<string, string>;
  code_revision?: string;
  versions: Record<string, string>;
};
export type Series = {
  experiment: string;
  dealers?: unknown[];
  runs?: unknown[];
  [key: string]: unknown;
};
export type SeriesArchive = Record<
  string,
  Record<string, Series | Record<string, Series>>
>;
export type ManifestArchive = Record<string, Record<string, Manifest>>;
