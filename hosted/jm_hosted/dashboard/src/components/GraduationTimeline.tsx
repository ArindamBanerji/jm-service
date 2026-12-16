import { useEffect, useMemo, useState } from "react";
import { getGraduation } from "../api";
import type { GraduationTransition } from "../types";

const LEVELS = ["SHADOW", "PROPOSE", "ACT"] as const;
const levelY = (level: GraduationTransition["new_level"]): number => 126 - LEVELS.indexOf(level) * 42;
const stamp = (value: string): string => new Date(value).toLocaleDateString([], { month: "short", day: "numeric" });

export function GraduationTimeline({ spaceId }: { spaceId: string }) {
  const [items, setItems] = useState<GraduationTransition[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    getGraduation(spaceId).then((result) => { if (active) setItems(result.items); })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Unable to load graduation history"); });
    return () => { active = false; };
  }, [spaceId]);

  const categories = useMemo(() => Array.from(new Set(items.map((item) => item.category_id))), [items]);
  if (error) return <p className="empty-copy">Graduation history unavailable.</p>;
  if (!items.length) return <p className="empty-copy">Categories remain in shadow until verified evidence earns a transition.</p>;
  const first = Math.min(...items.map((item) => new Date(item.timestamp).getTime()));
  const last = Math.max(...items.map((item) => new Date(item.timestamp).getTime()), first + 86400000);
  const x = (timestamp: string) => 150 + ((new Date(timestamp).getTime() - first) / (last - first)) * 610;
  const points = categories.flatMap((category) => items.filter((item) => item.category_id === category));
  return <div className="graduation-wrap">
    <svg className="line-chart graduation-chart" viewBox="0 0 800 170" role="img" aria-label="Graduation level timeline">
      {LEVELS.map((level, index) => <g key={level}><line className="grid-line" x1="140" y1={levelY(level)} x2="775" y2={levelY(level)} /><text className="axis-label" x="5" y={levelY(level) + 5}>{level}</text>{index === 0 && <text className="axis-label" x="150" y="164">{stamp(new Date(first).toISOString())}</text>}</g>)}
      {points.map((item) => <circle key={item.id} className={`graduation-dot ${item.new_level.toLowerCase()}`} cx={x(item.timestamp)} cy={levelY(item.new_level)} r="7"><title>{`${item.category_id}: ${item.previous_level} → ${item.new_level} on ${stamp(item.timestamp)}; ${item.evidence_snapshot.verified_count} verified, ${Math.round(item.evidence_snapshot.wilson_lower_bound * 100)}% Wilson lower bound; ${item.trigger}`}</title></circle>)}
    </svg>
    <div className="graduation-legend">{categories.map((category) => <span key={category}><i className="graduation-key" />{category}</span>)}</div>
  </div>;
}
