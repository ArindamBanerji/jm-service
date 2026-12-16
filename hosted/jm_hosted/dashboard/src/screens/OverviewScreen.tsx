import { useEffect, useMemo, useState } from "react";
import { getAccuracy, getGateTimeline, getOverview, getRecentDecisions } from "../api";
import type { CategoryAccuracy, DashboardOverview, GatePoint, RecentDecision } from "../types";
import { GraduationTimeline } from "../components/GraduationTimeline";

const percent = (value: number | null): string => value == null ? "—" : `${value.toFixed(1)}%`;
const date = (value: string): string => new Date(value).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

function StatCard({ label, value, tone = "default" }: { label: string; value: string | number; tone?: string }) {
  return <article className={`stat-card ${tone}`}><span>{label}</span><strong>{value}</strong></article>;
}

function AccuracyChart({ items }: { items: CategoryAccuracy[] }) {
  const width = 760;
  const rowHeight = 42;
  return <svg className="bar-chart" viewBox={`0 0 ${width} ${Math.max(120, items.length * rowHeight + 28)}`} role="img" aria-label="Accuracy by category">
    {items.map((item, index) => {
      const y = index * rowHeight + 12;
      const amount = item.accuracy == null ? 0 : item.accuracy * 100;
      return <g key={item.category}><text className="chart-label" x="0" y={y + 16}>{item.category}</text>
        <rect className="bar-track" x="150" y={y} width="500" height="22" rx="11" />
        <rect className="bar-fill" x="150" y={y} width={amount * 5} height="22" rx="11" />
        <text className="chart-value" x="672" y={y + 16}>{percent(item.accuracy_pct)}</text></g>;
    })}
  </svg>;
}

function GateChart({ points }: { points: GatePoint[] }) {
  const width = 800;
  const height = 190;
  const values = points.map((point) => point.running_accuracy == null ? 0 : point.running_accuracy * 100);
  const y = (value: number) => height - 28 - (value / 100) * (height - 52);
  const coordinates = values.map((value, index) => `${(index / Math.max(1, values.length - 1)) * width},${y(value)}`).join(" ");
  const theta = points.map((point) => point.theta_min == null ? 0 : Math.min(100, point.theta_min * 100));
  const thetaCoordinates = theta.map((value, index) => `${(index / Math.max(1, theta.length - 1)) * width},${y(value)}`).join(" ");
  return <svg className="line-chart" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Gate accuracy timeline">
    <line className="grid-line" x1="0" y1={y(0)} x2={width} y2={y(0)} /><line className="grid-line" x1="0" y1={y(50)} x2={width} y2={y(50)} /><line className="grid-line" x1="0" y1={y(100)} x2={width} y2={y(100)} />
    {coordinates && <polyline className="accuracy-line" points={coordinates} />}{thetaCoordinates && <polyline className="theta-line" points={thetaCoordinates} />}
    <text className="axis-label" x="6" y={y(100) - 6}>100%</text><text className="axis-label" x="6" y={y(50) - 6}>50%</text><text className="axis-label" x="6" y={y(0) - 6}>0%</text>
  </svg>;
}

export function OverviewScreen() {
  const [overview, setOverview] = useState<DashboardOverview | null>(null);
  const [categories, setCategories] = useState<CategoryAccuracy[]>([]);
  const [timeline, setTimeline] = useState<GatePoint[]>([]);
  const [recent, setRecent] = useState<RecentDecision[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    getOverview().then((next) => {
      if (!active) return undefined;
      setOverview(next);
      return Promise.all([getAccuracy(next.space.id), getGateTimeline(next.space.id), getRecentDecisions(next.space.id)]);
    }).then((data) => {
      if (!active || !data) return;
      setCategories(data[0].items); setTimeline(data[1].items); setRecent(data[2].items);
    }).catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Unable to load dashboard data"); });
    return () => { active = false; };
  }, []);

  const categoryItems = useMemo(() => categories.length ? categories : overview?.categories ?? [], [categories, overview]);
  if (error) return <section className="panel error-state"><h1>Dashboard unavailable</h1><p>{error}</p><p className="muted">Set the JM API key in local storage as <code>jm_api_key</code>.</p></section>;
  if (!overview) return <section className="panel loading-state"><span className="spinner" aria-hidden="true" /><p>Loading space overview…</p></section>;

  return <><section className="page-heading"><div><span className="section-kicker">Space overview</span><h1>Space: {overview.space.name}</h1></div><span className={`status-pill ${overview.space.status.toLowerCase()}`}>● {overview.space.status}</span></section>
    <section className="stat-grid" aria-label="Space statistics"><StatCard label="Total decisions" value={overview.total_decisions} /><StatCard label="Accuracy" value={percent(overview.accuracy_pct)} tone="accent" /><StatCard label="Conservation" value={overview.conservation} tone={overview.conservation.toLowerCase()} /><StatCard label="Gate status" value={overview.gate_status} tone={overview.gate_status.toLowerCase()} /></section>
    <section className="panel chart-panel"><div className="panel-heading"><div><span className="section-kicker">Evidence mix</span><h2>Accuracy by category</h2></div><span className="muted">Confirmed / verified</span></div>{categoryItems.length ? <AccuracyChart items={categoryItems} /> : <p className="empty-copy">No category decisions yet.</p>}</section>
    <section className="panel chart-panel"><div className="panel-heading"><div><span className="section-kicker">Last 100 decisions</span><h2>Gate timeline</h2></div><div className="legend"><span><i className="legend-line accuracy" />Accuracy</span><span><i className="legend-line theta" />theta_min</span></div></div>{timeline.length ? <GateChart points={timeline} /> : <p className="empty-copy">Score decisions to see the learning and gate trend.</p>}</section>
    <section className="panel chart-panel"><div className="panel-heading"><div><span className="section-kicker">Autonomy history</span><h2>Graduation timeline</h2></div><span className="muted">Evidence-backed level changes</span></div><GraduationTimeline spaceId={overview.space.id} /></section>
    <section className="panel recent-panel"><div className="panel-heading"><div><span className="section-kicker">Audit trail</span><h2>Recent decisions</h2></div><span className="muted">Last {recent.length}</span></div><div className="table-wrap"><table><thead><tr><th>Time</th><th>Category</th><th>Action</th><th>Verified</th><th>Correct</th></tr></thead><tbody>{recent.map((item) => <tr key={item.receipt_id}><td>{date(item.timestamp)}</td><td>{item.category}</td><td><span className="action-chip">{item.action}</span></td><td>{item.verified ? "Yes" : "Pending"}</td><td>{item.correct == null ? "—" : item.correct ? "Yes" : "No"}</td></tr>)}</tbody></table></div>{!recent.length && <p className="empty-copy">No decisions recorded yet.</p>}</section>
  </>;
}
