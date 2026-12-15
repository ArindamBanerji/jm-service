import { useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import { getEntities, getEntityDetail, getEntityTimeline, getRequestLog } from "../api";
import type { EntityDetail, EntityListItem, EntityTimelineEvent, RequestLogEntry } from "../types";

const percent = (value: number | null): string => value == null ? "—" : `${value.toFixed(1)}%`;
const date = (value: string | null): string => value ? new Date(value).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "—";

function TimelineChart({ events }: { events: EntityTimelineEvent[] }) {
  const width = 820;
  const height = 170;
  const points = events.map((event, index) => `${(index / Math.max(1, events.length - 1)) * width},${height - 28 - (index % 3) * 30}`.trim()).join(" ");
  return <svg className="line-chart entity-timeline-chart" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Entity temporal timeline">
    <line className="grid-line" x1="0" y1="142" x2={width} y2="142" />
    {points && <polyline className="accuracy-line" points={points} />}
    {events.map((event, index) => <circle className="timeline-dot" key={event.id ?? `${event.event_type}-${index}`} cx={(index / Math.max(1, events.length - 1)) * width} cy={height - 28 - (index % 3) * 30} r="5" />)}
  </svg>;
}

function FactorBars({ detail }: { detail: EntityDetail }) {
  const maximum = Math.max(1, ...detail.factor_importance.map((item) => item.importance));
  return <div className="factor-list">{detail.factor_importance.length ? detail.factor_importance.map((item) =>
    <div className="factor-row" key={item.factor}><div className="factor-label"><span>{item.factor}</span><strong>{item.missing ? "—" : item.importance.toFixed(2)}</strong></div>
      <div className="factor-track"><span style={{ width: `${Math.min(100, item.importance / maximum * 100)}%` }} /></div></div>) : <p className="empty-copy">No factor history is available yet.</p>}</div>;
}

function EntityTable({ items, selected, onSelect }: { items: EntityListItem[]; selected: string | null; onSelect: (id: string) => void }) {
  return <div className="table-wrap"><table className="entity-table"><thead><tr><th>Name</th><th>Type</th><th>Decisions</th><th>Accuracy</th><th>Last activity</th></tr></thead><tbody>{items.map((item) =>
    <tr className={selected === item.id ? "selected-row" : "clickable-row"} key={item.id} onClick={() => onSelect(item.id)} tabIndex={0} onKeyDown={(event) => { if (event.key === "Enter") onSelect(item.id); }}>
      <td><strong>{item.name}</strong></td><td>{item.entity_type}</td><td>{item.decisions}</td><td>{percent(item.accuracy_pct)}</td><td>{date(item.last_activity)}</td>
    </tr>)}{!items.length && <tr><td colSpan={5}><span className="empty-copy">No entities match this search.</span></td></tr>}</tbody></table></div>;
}

function EntityDetailPanel({ detail, timeline }: { detail: EntityDetail; timeline: EntityTimelineEvent[] }) {
  return <section className="panel entity-detail-panel"><div className="panel-heading"><div><span className="section-kicker">Entity detail</span><h2>{detail.entity.name}</h2></div><span className="status-pill">{detail.entity.entity_type}</span></div>
    <div className="detail-grid"><div><span className="section-kicker">Factor importance</span><FactorBars detail={detail} /></div><div><div className="panel-heading compact"><span className="section-kicker">Temporal timeline</span><span className="muted">{timeline.length} events</span></div>{timeline.length ? <TimelineChart events={timeline} /> : <p className="empty-copy">No temporal events yet.</p>}<div className="timeline-events">{timeline.slice(-5).reverse().map((event) => <span key={event.id ?? event.timestamp} className="timeline-event"><strong>{event.event_type}</strong> {date(event.timestamp)}</span>)}</div></div></div>
    <div className="linked-section"><div className="panel-heading compact"><div><span className="section-kicker">Dream graph</span><h3>Linked entities</h3></div><span className="muted">{detail.links.length} links</span></div><div className="link-chips">{detail.links.map((link) => <span className="link-chip" key={`${link.link_type}-${link.linked_entity_id}`}><strong>{link.linked_entity_name}</strong><small>{link.link_type}{link.evidence_count != null ? ` · ${link.evidence_count} observations` : ""}</small></span>)}{!detail.links.length && <p className="empty-copy">No co-occurrence or temporal links found.</p>}</div></div>
  </section>;
}

function RequestLog({ entries, filter, onFilter }: { entries: RequestLogEntry[]; filter: string; onFilter: (value: string) => void }) {
  return <section className="panel request-log-panel"><div className="panel-heading"><div><span className="section-kicker">Operational trace</span><h2>Request log</h2></div><label className="filter-label">Filter <select value={filter} onChange={(event) => onFilter(event.target.value)}><option value="">All</option><option value="score">Score</option><option value="verify">Verify</option><option value="entity">Entity</option><option value="connector">Connector</option></select></label></div><div className="table-wrap"><table><thead><tr><th>Time</th><th>Method</th><th>Path</th><th>Status</th><th>Latency</th></tr></thead><tbody>{entries.map((entry, index) => <tr key={`${entry.timestamp}-${index}`}><td>{date(entry.timestamp)}</td><td><span className="method-chip">{entry.method}</span></td><td className="path-cell">{entry.path}</td><td className={entry.status >= 400 ? "status-error" : "status-ok"}>{entry.status}</td><td>{entry.latency_ms.toFixed(2)} ms</td></tr>)}{!entries.length && <tr><td colSpan={5}><span className="empty-copy">No matching requests yet.</span></td></tr>}</tbody></table></div></section>;
}

export function EntitiesScreen() {
  const [items, setItems] = useState<EntityListItem[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<EntityDetail | null>(null);
  const [timeline, setTimeline] = useState<EntityTimelineEvent[]>([]);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [logFilter, setLogFilter] = useState("");
  const [logs, setLogs] = useState<RequestLogEntry[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { getEntities(query).then((response) => setItems(response.items)).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "Unable to load entities")); }, [query]);
  useEffect(() => {
    let active = true;
    const refresh = () => getRequestLog(logFilter).then((response) => { if (active) setLogs(response.items); }).catch(() => undefined);
    refresh(); const timer = window.setInterval(refresh, 15000);
    return () => { active = false; window.clearInterval(timer); };
  }, [logFilter]);
  useEffect(() => {
    if (!selectedId) { setDetail(null); setTimeline([]); return; }
    Promise.all([getEntityDetail(selectedId), getEntityTimeline(selectedId)]).then(([nextDetail, nextTimeline]) => { setDetail(nextDetail); setTimeline(nextTimeline.items); }).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "Unable to load entity detail"));
  }, [selectedId]);

  const selected = useMemo(() => items.find((item) => item.id === selectedId), [items, selectedId]);
  const submitSearch = (event: FormEvent<HTMLFormElement>) => { event.preventDefault(); setQuery(search.trim()); };
  if (error) return <section className="panel error-state"><h1>Entities unavailable</h1><p>{error}</p></section>;
  return <>
    <section className="page-heading"><div><span className="section-kicker">Entity explorer</span><h1>Entities</h1></div><span className="muted">Select an entity to inspect its judgment history.</span></section>
    <section className="panel entity-list-panel"><div className="panel-heading"><div><span className="section-kicker">Searchable inventory</span><h2>Entity list</h2></div><form className="entity-search" onSubmit={submitSearch}><input aria-label="Search entities" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search by name" /><button type="submit">Search</button></form></div><EntityTable items={items} selected={selected?.id ?? null} onSelect={setSelectedId} /></section>
    {detail && <EntityDetailPanel detail={detail} timeline={timeline} />}
    <RequestLog entries={logs} filter={logFilter} onFilter={setLogFilter} />
  </>;
}
