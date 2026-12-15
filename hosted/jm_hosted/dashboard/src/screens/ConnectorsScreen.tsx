import { useCallback, useEffect, useState } from "react";
import {
  getConnectorStatuses, getDreamStatus, getFeedbackQueue, getMergeCandidates,
  resolveFeedback, resolveMerge, syncConnector, triggerDream,
} from "../api";
import type { ConnectorStatus, DreamStatus, FeedbackQueueItem, MergeCandidate } from "../types";

const date = (value: string | null): string => value ? new Date(value).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "Never";

function ConnectorCard({ item, onSync, syncing }: { item: ConnectorStatus; onSync: (name: string) => void; syncing: boolean }) {
  return <article className="connector-card">
    <div className="connector-card-heading"><div><span className="section-kicker">Connector</span><h3>{item.label}</h3></div><span className={`connector-status ${item.mode === "mock" ? "mock" : "live"}`}><i />{item.mode === "mock" ? "Mock mode" : item.status}</span></div>
    <dl className="connector-metrics"><div><dt>Last sync</dt><dd>{date(item.last_sync)}</dd></div><div><dt>Events</dt><dd>{item.event_count}</dd></div><div><dt>Errors</dt><dd className={item.error_count ? "status-error" : "status-ok"}>{item.error_count}</dd></div></dl>
    <button className="action-button" type="button" disabled={syncing} onClick={() => onSync(item.name)}>{syncing ? "Syncing…" : "Sync now"}</button>
    {item.last_error && <p className="connector-error">{item.last_error}</p>}
  </article>;
}

function DreamCard({ dream, onTrigger, triggering }: { dream: DreamStatus | null; onTrigger: () => void; triggering: boolean }) {
  return <article className="connector-card dream-card"><div className="connector-card-heading"><div><span className="section-kicker">Background enrichment</span><h3>Dream worker</h3></div><span className="connector-status live"><i />Active</span></div>
    <dl className="connector-metrics"><div><dt>Last run</dt><dd>{date(dream?.last_run ?? null)}</dd></div><div><dt>Processed</dt><dd>{dream?.events_processed ?? 0}</dd></div><div><dt>Patterns</dt><dd>{dream?.patterns_found ?? 0}</dd></div></dl>
    <button className="action-button" type="button" disabled={triggering} onClick={onTrigger}>{triggering ? "Running…" : "Trigger cycle"}</button>
  </article>;
}

function FeedbackQueue({ items, onResolve }: { items: FeedbackQueueItem[]; onResolve: (id: string, action: "confirm" | "override" | "skip") => void }) {
  return <section className="panel queue-panel"><div className="panel-heading"><div><span className="section-kicker">Expert feedback loop</span><h2>Feedback queue</h2></div><span className="muted">{items.length} pending</span></div>
    {items.length ? <div className="queue-list">{items.map((item) => <div className="queue-row" key={item.id}><div><strong>{item.action ?? item.preferred_action}</strong><span className="muted">{item.category ?? "Uncategorized"} · {date(item.created_at)}</span></div><div className="queue-actions"><button className="quiet-button" type="button" onClick={() => onResolve(item.id, "confirm")}>Confirm</button><button className="quiet-button" type="button" onClick={() => onResolve(item.id, "override")}>Override</button><button className="quiet-button" type="button" onClick={() => onResolve(item.id, "skip")}>Skip</button></div></div>)}</div> : <p className="empty-copy">No decisions pending review.</p>}
  </section>;
}

function MergeQueue({ items, onResolve }: { items: MergeCandidate[]; onResolve: (id: string, action: "merge" | "reject" | "defer") => void }) {
  return <section className="panel queue-panel"><div className="panel-heading"><div><span className="section-kicker">Entity resolution</span><h2>Merge candidates</h2></div><span className="muted">{items.length} pending</span></div>
    {items.length ? <div className="queue-list">{items.map((item) => <div className="queue-row" key={item.id}><div><strong>{item.entity_a.name} <span aria-hidden="true">↔</span> {item.entity_b.name}</strong><span className="muted">{Math.round(item.confidence * 100)}% confidence · {item.source}</span></div><div className="queue-actions"><button className="quiet-button" type="button" onClick={() => onResolve(item.id, "merge")}>Merge</button><button className="quiet-button" type="button" onClick={() => onResolve(item.id, "reject")}>Reject</button><button className="quiet-button" type="button" onClick={() => onResolve(item.id, "defer")}>Review later</button></div></div>)}</div> : <p className="empty-copy">No merge candidates.</p>}
  </section>;
}

export function ConnectorsScreen() {
  const [connectors, setConnectors] = useState<ConnectorStatus[]>([]);
  const [dream, setDream] = useState<DreamStatus | null>(null);
  const [feedback, setFeedback] = useState<FeedbackQueueItem[]>([]);
  const [merges, setMerges] = useState<MergeCandidate[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => Promise.all([getConnectorStatuses(), getDreamStatus(), getFeedbackQueue(), getMergeCandidates()]).then(([connectorData, dreamData, feedbackData, mergeData]) => {
    setConnectors(connectorData.items); setDream(dreamData); setFeedback(feedbackData.items); setMerges(mergeData.items);
  }), []);

  useEffect(() => { load().catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "Unable to load connector data")); }, [load]);

  const run = async (key: string, operation: () => Promise<unknown>) => {
    setBusy(key); setError(null);
    try { await operation(); await load(); } catch (reason: unknown) { setError(reason instanceof Error ? reason.message : "Dashboard action failed"); } finally { setBusy(null); }
  };

  if (error && !connectors.length) return <section className="panel error-state"><h1>Connectors unavailable</h1><p>{error}</p></section>;
  return <><section className="page-heading"><div><span className="section-kicker">Operations</span><h1>Connectors</h1></div><span className="muted">Ingestion, enrichment and review</span></section>
    {error && <p className="inline-error" role="alert">{error}</p>}
    <section className="connector-grid">{connectors.map((item) => <ConnectorCard key={item.name} item={item} syncing={busy === `sync:${item.name}`} onSync={(name) => void run(`sync:${name}`, () => syncConnector(name))} />)}<DreamCard dream={dream} triggering={busy === "dream"} onTrigger={() => void run("dream", triggerDream)} /></section>
    <FeedbackQueue items={feedback} onResolve={(id, action) => void run(`feedback:${id}`, async () => { await resolveFeedback(id, action); })} />
    <MergeQueue items={merges} onResolve={(id, action) => void run(`merge:${id}`, async () => { await resolveMerge(id, action); })} />
  </>;
}
