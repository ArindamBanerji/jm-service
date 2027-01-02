import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Decisions } from './Decisions'
import { GateStatusBadge } from '../components/shared/GateStatusBadge'
import { LoadingSkeleton } from '../components/shared/LoadingSkeleton'
import { ErrorBoundary } from '../components/shared/ErrorBoundary'
import { ApiError } from '../components/shared/ApiProvider'
import { evalDocs } from './RegistrationSuccess'
import type { Space } from '../workspace'
import { Accuracy, Failure, Meter, Panel, Range } from './panels'
import {
  alertDelta,
  detailPath,
  fmt,
  spacePath,
  stamp,
  useChains,
  useInterval,
  useRead,
  useReads,
  useSpaceAlerts,
  useTenant,
  type Gates,
  type Ledger,
  type Overview,
} from './data'

function SpaceCard({
  space,
  totals,
  totalsLoading,
  totalsError,
  retryTotals,
}: {
  space: Space
  totals?: Overview
  totalsLoading: boolean
  totalsError?: Error
  retryTotals: () => void
}) {
  const base = spacePath(space.id)
  const gate = useRead<Gates>(base + '/gate')
  const pending = totals ? Math.max(0, totals.total_decisions - totals.verified) : null
  const accuracyLabel = totals && (totals.verified < 10
    ? 'Collecting data'
    : totals.accuracy == null
      ? '— (not enough data)'
      : Math.round(totals.accuracy * 100) + '% accuracy')
  return (
    <article className="space-card">
      <div className="space-label">
        <span className="space-symbol" aria-hidden="true">
          ▱
        </span>
        <Range space={space} />
      </div>
      <h3>
        <Link className="space-link" to={detailPath(space.id)}>
          {space.config.name}
          <span aria-hidden="true">↗</span>
        </Link>
      </h3>
      <p className="minor">Created <time dateTime={space.created_at}>{stamp(space.created_at)}</time></p>
      {totalsLoading ? (
        <LoadingSkeleton variant="card" />
      ) : (
        totals && (
          <dl className="metrics">
            <div>
              <dt>Decisions</dt>
              <dd>{fmt(totals.total_decisions)}{accuracyLabel && <small className="minor space-accuracy">{accuracyLabel}</small>}</dd>
            </div>
            <div>
              <dt>Verified</dt>
              <dd>{fmt(totals.verified)}</dd>
            </div>
            <div>
              <dt title="Percentage of verified decisions where the top-ranked action matched the expert's correction.">Accuracy</dt>
              <dd>
                <Accuracy value={totals.accuracy} delta={totals.trend_7d} />
              </dd>
            </div>
          </dl>
        )
      )}
      {pending !== null && (pending > 0
        ? <Link className="review-link" to={detailPath(space.id) + '/expert'}>Pending review: {fmt(pending)}</Link>
        : <span>Pending review: 0</span>)}
      {totalsError && <Failure retry={retryTotals} />}
      {gate.loading && <LoadingSkeleton variant="text" />}
      {gate.error && <Failure retry={gate.retry} />}
      {gate.data && (
        <>
          <div className="tags" title="CLOSED = scoring but not yet learning. OPEN = enough verified evidence to update centroids.">
            {gate.data.categories.map((g) => (
              <span key={g.category}>
                {g.category} <GateStatusBadge status={g.status} />
              </span>
            ))}
          </div>
          {gate.data.categories[0] && <div title="The mathematical gate that prevents learning from insufficient evidence."><small>{gate.data.categories[0].category} conservation</small><Meter gate={gate.data.categories[0]} /></div>}
        </>
      )}
    </article>
  )
}
function ChainMonitor({ spaces }: { spaces: Space[] }) {
  const { chains, failed, retry } = useChains(spaces)
  if (!chains.length && !failed) return null
  return (
    <Panel title="Chain monitor">
      {failed && <Failure retry={retry} />}
      <ul className="rows">
        {chains.map((c) => (
          <li key={c.chain_id}>
            <Link to={detailPath(c.source_space_id) + '#chains'}>
              {spaces.find((s) => s.id === c.source_space_id)?.config.name} → {c.target_name}
            </Link>
            <span className="minor">
              {c.last_propagated_at ? stamp(c.last_propagated_at) : 'Awaiting propagation'}
            </span>
            <span className="chip">{fmt(c.propagation_count)} propagated</span>
          </li>
        ))}
      </ul>
    </Panel>
  )
}
function CohortSummary({ spaces }: { spaces: Space[] }) {
  const notices = useSpaceAlerts(spaces)
  const agents = useReads<{ cohorts: { group_key: string }[] }>(
    notices.available ? spaces.map((s) => spacePath(s.id) + '/cohorts?period=all') : []
  )
  if (!notices.available && !notices.failed) return null
  const list = notices.alerts
  const count = new Set(agents.rows.flatMap((r) => r.data?.cohorts.map((c) => c.group_key) ?? [])).size
  const target = list[0]?.space ?? spaces.find((_, i) => notices.rows[i]?.data)
  return (
    <Panel
      title="Cohort health"
      tools={target && <Link to={detailPath(target.id) + '#cohorts'}>View alerts for {target.config.name}</Link>}
    >
      {notices.failed && <Failure retry={notices.retry} />}
      {agents.rows.some((r) => r.error) && <Failure retry={agents.retry} />}
      <p className="summary-line">
        {agents.loading || agents.rows.some((r) => r.error)
          ? 'Agent count unavailable'
          : fmt(count) + ' agents'}
        <span className={'chip ' + (list.length ? 'warning' : 'neutral')}>
          {list.length} active alerts
        </span>
      </p>
      <ul className="rows">
        {list.slice(0, 3).map((a, i) => (
          <li key={i}>
            <Link to={detailPath(a.space.id) + '#cohorts'}>{a.agent_id}</Link>
            <span>{a.alert_type.replaceAll('_', ' ')}</span>
            <strong>{alertDelta(a.alert_type, a.delta)}</strong>
          </li>
        ))}
      </ul>
    </Panel>
  )
}
type Recent = {
  items: { receipt_id: string; timestamp: string; action: string; verdict: string | null }[]
}
function Activity({ spaces }: { spaces: Space[] }) {
  const [open, setOpen] = useState(true), [showAll, setShowAll] = useState(false)
  const { usage } = useTenant()
  const free = usage?.plan === 'free'
  const ledger = useReads<Ledger>(
    open && !free ? spaces.map((s) => spacePath(s.id) + '/ledger?newest_first=true&limit=20') : []
  )
  const limited = !open ? [] : free ? spaces : spaces.filter((_, i) => {
    const e = ledger.rows[i]?.error
    return e instanceof ApiError && [403, 404].includes(e.status)
  })
  const recent = useReads<Recent>(
    limited.map((s) => 'dashboard/recent-decisions?space_id=' + encodeURIComponent(s.id) + '&limit=20')
  )
  function refresh() {
    ledger.retry()
    recent.retry()
  }
  useInterval(() => {
    if (open) refresh()
  }, 30_000)
  const events = ledger.rows.flatMap((r, i) =>
    (r.data?.items ?? []).map((e) => ({
      id: e.event_id,
      at: e.at,
      space: spaces[i],
      kind: e.kind,
      outcome: e.data.verdict ?? e.data.action,
      count: 1,
    }))
  )
  recent.rows.forEach((r, i) =>
    r.data?.items.forEach((e) =>
      events.push({
        id: e.receipt_id,
        at: e.timestamp,
        space: limited[i],
        kind: 'score',
        outcome: e.verdict ?? e.action,
        count: 1,
      })
    )
  )
  events.sort((a, b) => Date.parse(b.at) - Date.parse(a.at))
  const grouped = events.reduce<typeof events>((rows, event) => {
    const previous = rows.at(-1)
    if (
      previous &&
      previous.space.id === event.space.id &&
      previous.kind === event.kind &&
      stamp(previous.at) === stamp(event.at)
    ) {
      previous.id += ',' + event.id
      previous.count += event.count
      return rows
    }
    rows.push({ ...event })
    return rows
  }, [])
  const failed =
    ledger.rows.some(
      (r) => r.error && !(r.error instanceof ApiError && [403, 404].includes(r.error.status))
    ) || recent.rows.some((r) => r.error)
  return (
    <Panel
      title="Recent activity"
      tools={
        <div className="button-row">
          <button className="quiet" onClick={refresh} disabled={!open}>
            Refresh
          </button>
          <button className="quiet" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? 'Collapse' : 'Expand'}
          </button>
        </div>
      }
    >
      {open && (
        <>
          {failed && <Failure retry={refresh} />}
          {(ledger.loading || recent.loading) && <LoadingSkeleton variant="table" />}
          {!!limited.length && (
            <small>Showing recent decisions for spaces with limited ledger access.</small>
          )}
          {!failed && !ledger.loading && !recent.loading && !events.length && <p>No recent activity.</p>}
          <ol className="rows activity">
            {grouped.slice(0, showAll ? undefined : 10).map((e) => (
              <li key={e.space.id + e.id}>
                <span aria-hidden="true" className="event-mark">
                  {e.kind === 'score' ? '↗' : '✓'}
                </span>
                <div>
                  <Link to={detailPath(e.space.id) + '#decisions'}>{e.space.config.name}</Link>
                  <small>
                    {e.count > 1
                      ? e.count + ' decisions ' + (e.kind === 'score' ? 'scored' : 'verified')
                      : (e.kind === 'score' ? 'Scored' : 'Verified') + ' · ' + e.outcome}
                  </small>
                </div>
                <time>{stamp(e.at)}</time>
              </li>
            ))}
          </ol>
          {grouped.length > 10 && (
            <button className="quiet" onClick={() => setShowAll((value) => !value)}>
              {showAll ? 'Show less' : 'Show more'}
            </button>
          )}
        </>
      )}
    </Panel>
  )
}
import { MemorySummary } from './EntityMemoryPanel'
import { DriftSummary } from './DriftPanel'

export function DashboardPage() {
  const [query] = useSearchParams()
  const { spaces } = useTenant()
  if (query.has('space_id')) {
    const space = spaces.find(s => s.id === query.get('space_id'))
    const run = query.get('run_id')
    return <div className="product"><header className="page-heading"><h1>Dashboard</h1>
      <Link to="/">Clear filters</Link></header>
      {space ? <><h2>{space.config.name}</h2>{run && <p className="run-key">Ragas run · {run}</p>}
        <Decisions key={JSON.stringify([space.id, run])} space={space} ragasRun={run} /></>
        : <p role="alert">This space is unavailable in your workspace.</p>}
    </div>
  }
  return <WorkspaceDashboard />
}

function WorkspaceDashboard() {
  const { spaces, usage, usageError, retry } = useTenant()
  const summaries = useReads<Overview>(spaces.map(s => spacePath(s.id) + '/dashboard?summary_only=true'))
  const needsGuidance = !summaries.loading && summaries.rows.every(row => row.data) &&
    summaries.rows.reduce((sum, row) => sum + (row.data?.total_decisions ?? 0), 0) < 10
  const fraction = usage?.usage_pct ?? (usage?.quota ? usage.scored / usage.quota : 0)
  const usageClass = fraction >= .95 ? 'usage-critical' : fraction >= .8 ? 'usage-warning' : undefined
  return (
    <div className="product">
      <header className="page-heading">
        <h1>Dashboard</h1>
      </header>
      <Panel title="Monthly usage" tools={usage?.plan && <span className="plan">{usage.plan}</span>}>
        {usageError && <Failure retry={retry} text={usage ? 'Showing previously loaded usage.' : 'Usage temporarily unavailable'}/>}
        {usage ? (
          <>
            <div className="usage-metric">
              <strong>{fmt(usage.scored)}</strong>
              <span>of {usage.quota == null ? 'unlimited' : fmt(usage.quota)} decisions</span>
            </div>
            {usage.quota != null && usage.quota > 0 && (
              <progress className={usageClass} aria-label="Decisions used this month" value={usage.scored} max={usage.quota} />
            )}
            {(usage.plan === 'free' || fraction >= .8) && <a href="#pricing">Upgrade</a>}
          </>
        ) : (
          !usageError && <LoadingSkeleton variant="text" />
        )}
      </Panel>
      {!spaces.length ? (
        <section className="ui-panel first-space">
          <h2>Create your first decision space</h2>
          <p>Run the <a href={evalDocs + '#quickstart'}>Python quickstart</a> to create a space and score your first decision, or set one up here.</p>
          <Link className="action" to="/onboarding" state={{createSpace: true}}>
            Create new space
          </Link>
        </section>
      ) : (
        <>
          {needsGuidance && <Panel title="What next">
            <p>Score your first decisions via the API or SDK, then verify the outcomes. The conservation gate opens when enough evidence accumulates.</p>
            <div className="button-row"><a href="/docs/quickstart">Quickstart</a><a href="/jm/docs">API docs</a></div>
          </Panel>}
          <section aria-label="Decision spaces">
            <header className="panel-head">
              <h2>
                Decision spaces <span className="chip">{spaces.length}</span>
              </h2>
            </header>
            <div className="space-grid">
              {spaces.map((s, i) => (
                <ErrorBoundary key={s.id}>
                  <SpaceCard
                    space={s}
                    totals={summaries.rows[i]?.data}
                    totalsLoading={summaries.loading}
                    totalsError={summaries.rows[i]?.error}
                    retryTotals={summaries.retry}
                  />
                </ErrorBoundary>
              ))}
              <Link to="/onboarding" state={{createSpace: true}} className="create-card">
                <span aria-hidden="true">＋</span>Create new space
              </Link>
            </div>
          </section>
          <ErrorBoundary>
            {usage?.plan && ['starter', 'pro', 'business', 'enterprise'].includes(usage.plan) && <ChainMonitor spaces={spaces} />}
          </ErrorBoundary>
          <ErrorBoundary>
            {usage?.plan && ['pro', 'business', 'enterprise'].includes(usage.plan) && <CohortSummary spaces={spaces} />}
          </ErrorBoundary>
          <ErrorBoundary>
            {usage?.plan && ['pro', 'business', 'enterprise'].includes(usage.plan) && <MemorySummary spaces={spaces}/>}
          </ErrorBoundary>
          <ErrorBoundary>
            {usage?.plan && ['business','enterprise'].includes(usage.plan) && <DriftSummary spaces={spaces}/>}
          </ErrorBoundary>
          <ErrorBoundary>
            <Activity spaces={spaces} />
          </ErrorBoundary>
        </>
      )}
    </div>
  )
}
