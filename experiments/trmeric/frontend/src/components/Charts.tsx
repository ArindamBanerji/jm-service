import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { pct } from "../api";
export type Series = {
  key: string;
  name: string;
  color: string;
  dashed?: boolean;
};
export const learningLines: Series[] = [
  { key: "gae_mean", name: "Learning policy", color: "var(--line)" },
  {
    key: "frozen_mean",
    name: "Frozen policy",
    color: "var(--baseline)",
    dashed: true,
  },
];
export function CurveChart({
  data,
  lines,
  compact = false,
  breakAt,
}: {
  data: Record<string, number | null>[];
  lines: Series[];
  compact?: boolean;
  breakAt?: number;
}) {
  const values = data.flatMap((d) =>
    lines.map((l) => d[l.key]).filter((v): v is number => typeof v === "number" && Number.isFinite(v))
  );
  if (!values.length) return <p>Accuracy series unavailable.</p>;
  const lo = Math.max(0, Math.floor((Math.min(...values) - 0.025) * 20) / 20);
  const hi = Math.min(1, Math.ceil((Math.max(...values) + 0.025) * 20) / 20);
  return (
    <div
      className={"curve" + (compact ? " compact" : "")}
      role="img"
      aria-label={
        lines.map((l) => l.name).join(" and ") + " accuracy by decision count"
      }
    >
      <ResponsiveContainer width="100%" height="100%">
        <LineChart
          data={data}
          margin={{ left: -16, right: 14, top: 8, bottom: 0 }}
        >
          <CartesianGrid
            stroke="var(--grid)"
            strokeDasharray="3 5"
            vertical={false}
          />
          <XAxis
            dataKey="decisions"
            type="number"
            domain={["dataMin", "dataMax"]}
            ticks={
              data.length <= 8
                ? data.map((d) => Number(d.decisions))
                : undefined
            }
            tick={{ fill: "var(--tick)", fontSize: 11 }}
            axisLine={false}
            tickLine={false}
            tickMargin={8}
          />
          <YAxis
            domain={[lo, hi]}
            tickFormatter={(n) => pct(n, 0)}
            tick={{ fill: "var(--tick)", fontSize: 11 }}
            tickCount={4}
            axisLine={false}
            tickLine={false}
          />
          <Tooltip
            labelFormatter={(v) => "Decision " + v}
            formatter={(v: number) => pct(v)}
            contentStyle={{
              background: "var(--panel)",
              color: "var(--text)",
              border: "1px solid var(--border)",
              borderRadius: 8,
            }}
          />
          {breakAt && (
            <ReferenceLine
              x={breakAt}
              stroke="var(--amber)"
              strokeDasharray="3 3"
            />
          )}
          {lines.map((l) => (
            <Line
              key={l.key}
              type="linear"
              dataKey={l.key}
              name={l.name}
              stroke={l.color}
              strokeWidth={l.dashed ? 2 : 3}
              strokeDasharray={l.dashed ? "5 4" : undefined}
              dot={
                data.length <= 8
                  ? { r: 3, strokeWidth: 2, fill: "var(--plot-bg)" }
                  : false
              }
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
      <small className="plot-caption">Decisions · accuracy (%)</small>
    </div>
  );
}
export function Legend({ lines }: { lines: Series[] }) {
  return (
    <div className="legend">
      {lines.map((l) => (
        <span key={l.key}>
          <i
            style={{
              borderColor: l.color,
              borderTopStyle: l.dashed ? "dashed" : "solid",
            }}
          />
          {l.name}
        </span>
      ))}
    </div>
  );
}
