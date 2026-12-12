import {
  Bar,
  BarChart,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { label, type Rank } from "../api";
export function FactorRankingChart({ ranking }: { ranking: Rank[] }) {
  const data = ranking.map((r) => ({ ...r, name: label(r.factor) }));
  if (!data.length) return <p>Factor ranking unavailable.</p>;
  return (
    <div
      className="rank-chart"
      role="img"
      aria-label={"Factor ranking led by " + data[0].name}
    >
      <ResponsiveContainer width="100%" height="100%">
        <BarChart
          layout="vertical"
          data={data}
          margin={{ left: 0, right: 12, top: 2, bottom: 0 }}
        >
          <XAxis
            type="number"
            domain={[0, Math.max(0.08, ...data.map((r) => r.importance))]}
            tick={{ fill: "var(--tick)", fontSize: 10 }} tickCount={3} axisLine={false} tickLine={false}
          />
          <YAxis
            dataKey="name"
            type="category"
            width={132}
            axisLine={false}
            tickLine={false}
            tick={{ fill: "var(--muted)", fontSize: 11 }}
          />
          <Tooltip
            cursor={{ fill: "var(--wash)" }}
            formatter={(v: number) => [v.toFixed(4), "Variance"]}
            contentStyle={{
              background: "var(--panel)",
              border: "1px solid var(--border)",
            }}
          />
          <Bar
            dataKey="importance"
            barSize={12}
            radius={[0, 3, 3, 0]}
            isAnimationActive={false}
          >
            {data.map((r, i) => (
              <Cell
                key={r.factor}
                fill={i ? "var(--soft-bar)" : "var(--accent)"}
              />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
      <small className="plot-caption">Between-action variance</small>
    </div>
  );
}
