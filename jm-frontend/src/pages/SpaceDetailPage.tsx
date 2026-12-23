import { useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { GateStatusBadge } from '../components/shared/GateStatusBadge'
import { LoadingSkeleton } from '../components/shared/LoadingSkeleton'
import { ErrorBoundary } from '../components/shared/ErrorBoundary'
import type { Space } from '../workspace'
import { Accuracy, Failure, Meter, Panel, Range } from './panels'
import {
  formatFactorName,
  fmt,
  percent,
  spacePath,
  stamp,
  useChains,
  useRead,
  useReads,
  useTenant,
  type Gates,
  type Overview,
  type Point,
  type Chain,
} from './data'
import { Decisions } from './Decisions'
import { Feedback, Transfers } from './SpaceActions'
import { alertDelta } from './data'
import type { CohortAlert } from '../workspace'

function Chart({ points, accuracy = false }: { points: Point[]; accuracy?: boolean }) {
  const ordered = [...points].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp))
  const series = accuracy
    ? [ordered.map((p) => p.running_accuracy)]
    : [ordered.map((p) => p.signal), ordered.map((p) => p.theta_min)]
  const max = Math.max(1, ...series.flatMap((s) => s.map((v) => v ?? 0)))
  if (!series.some((s) => s.some((n) => n != null)))
    return <p className="minor">No measured history yet.</p>
  const times = ordered.map((p) => Date.parse(p.timestamp)),
    span = times[times.length - 1] - times[0]
  const x = (i: number) => 8 + 484 * (span ? (times[i] - times[0]) / span : 0)
  const y = (n: number) => 94 - (84 * n) / max
  return (
    <figure className={accuracy ? 'spark' : 'chart'}>
      <svg
        role="img"
        aria-label={accuracy ? 'Accuracy trend' : 'Signal and threshold over time'}
        viewBox="0 0 500 100"
      >
        {[10, 52, 94].map((row) => (
          <line key={row} x1="8" x2="492" y1={row} y2={row} className="gridline" />
        ))}
        {series.map((s, k) => (
          <g key={k} className={k ? 'threshold-line' : 'signal-line'}>
            <path
              d={s
                .map((n, i) =>
                  n == null ? '' : (i && s[i - 1] != null ? 'L' : 'M') + x(i) + ' ' + y(n)
                )
                .join(' ')}
            />
            {s.map(
              (n, i) =>
                n != null && (
                  <circle key={i} cx={x(i)} cy={y(n)} r="2">
                    <title>
                      {stamp(ordered[i].timestamp)} · {accuracy ? fmt(n) : n.toFixed(2)}
                    </title>
                  </circle>
                )
            )}
          </g>
        ))}
      </svg>
      <figcaption>
        {accuracy ? 'Accuracy' : `Signal ━ ${ordered.at(-1)?.signal?.toFixed(2) ?? '—'}   Threshold ┄ ${ordered.at(-1)?.theta_min?.toFixed(2) ?? '—'}`} · {stamp(ordered[0].timestamp)} –{' '}
        {stamp(ordered.at(-1)?.timestamp)}
      </figcaption>
    </figure>
  )
}
function OverviewTab({ space }: { space: Space }) {
  const base = spacePath(space.id),
    cfg = space.config
  const gates = useRead<Gates>(base + '/gate'),
    totals = useRead<Overview>(base + '/dashboard?summary_only=true'),
    history = useRead<{ items: Point[] }>(base + '/dashboard/timeline')
  const [selected, select] = useState(cfg.categories?.[0] ?? '')
  const points = history.data?.items ?? []
  return (
    <>
      <Panel title="Space configuration">
        <dl className="config-list">
          {Object.entries({
            Name: cfg.name,
            Categories: cfg.categories?.join(', '),
            Actions: cfg.actions?.join(', '),
            Factors: cfg.factors?.map(formatFactorName).join(', '),
            Created: space.created_at ? stamp(space.created_at) : 'Not recorded',
            ...(cfg.effective_from ? { 'Effective from': cfg.effective_from } : {}),
            ...(cfg.effective_until ? { 'Effective until (exclusive)': cfg.effective_until } : {}),
          }).map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{v || '—'}</dd>
            </div>
          ))}
        </dl>
      </Panel>
      <Panel title="Decision performance">
        {totals.error && <Failure retry={totals.retry} />}
        {totals.loading && <LoadingSkeleton variant="card" />}
        {totals.data && (
          <dl className="metrics">
            <div>
              <dt>Decisions</dt>
              <dd>{fmt(totals.data.total_decisions)}</dd>
            </div>
            <div>
              <dt>Verified</dt>
              <dd>{fmt(totals.data.verified)}</dd>
            </div>
            <div>
              <dt>Accuracy</dt>
              <dd>
                <Accuracy value={totals.data.accuracy} delta={totals.data.trend_7d} />
              </dd>
            </div>
          </dl>
        )}
        {history.data && <Chart points={points} accuracy />}
      </Panel>
      <Panel title="Category gates">
        {gates.loading && <LoadingSkeleton variant="table" />}
        {gates.error && <Failure retry={gates.retry} />}
        {gates.data && (
          <div className="scroll-table">
            <table>
              <thead>
                <tr>
                  {['Category', 'Verified', 'Accuracy', 'Alpha', 'q', 'Signal', 'Theta', 'Status'].map(
                    (h) => (
                      <th key={h}>{h}</th>
                    )
                  )}
                </tr>
              </thead>
              <tbody>
                {gates.data.categories.map((g) => (
                  <tr key={g.category}>
                    <th>{g.category}</th>
                    <td>{fmt(g.verified)}</td>
                    <td>
                      <Accuracy value={g.q} />
                    </td>
                    <td>{g.alpha.toFixed(2)}</td>
                    <td>{fmt(g.q)}</td>
                    <td>{g.signal.toFixed(2)}</td>
                    <td>{g.theta?.toFixed(2) ?? '—'}</td>
                    <td>
                      <GateStatusBadge status={g.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      <Panel
        title="Conservation history"
        tools={
          <label>
            Category{' '}
            <select value={selected} onChange={(e) => select(e.target.value)}>
              {cfg.categories?.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </label>
        }
      >
        {history.loading && <LoadingSkeleton variant="chart" />}
        {history.error ? (
          <Failure retry={history.retry} />
        ) : (
          history.data && <Chart points={points.filter((p) => p.category === selected)} />
        )}
      </Panel>
    </>
  )
}
function GateTab({ id }: { id: string }) {
  const r = useRead<Gates>(spacePath(id) + '/gate')
  return (
    <Panel title="Conservation gates">
      {r.loading && <LoadingSkeleton variant="card" />}
      {r.error && <Failure retry={r.retry} />}
      <div className="gate-grid">
        {r.data?.categories.map((g) => (
          <article className="gate-card" key={g.category}>
            <header className="panel-head">
              <h3>{g.category}</h3>
              <GateStatusBadge status={g.status} />
            </header>
            <Meter gate={g} />
            <dl className="config-list">
              {Object.entries({
                Verified: fmt(g.verified),
                Accuracy: percent(g.q),
                Alpha: g.alpha.toFixed(2),
                q: fmt(g.q),
              }).map(([k, v]) => (
                <div key={k}>
                  <dt>{k}</dt>
                  <dd>{v}</dd>
                </div>
              ))}
            </dl>
            {g.status === 'CLOSED' && (
              <small>
                {g.verified < 20
                  ? 'Needs at least ' + (20 - g.verified) + ' more verifications.'
                  : 'Verification floor met. Gate remains closed.'}
              </small>
            )}
          </article>
        ))}
      </div>
    </Panel>
  )
}
function Chains({ id, chains, spaces }: { id: string; chains: Chain[]; spaces: Space[] }) {
  const incoming = chains.filter((c) => c.target_space_id === id),
    outgoing = chains.filter((c) => c.source_space_id === id)
  const sources = [...new Set([id, ...incoming.map((c) => c.source_space_id)])]
  const r = useReadsForHistory(sources)
  const events = r.rows
    .flatMap((row) => row.data?.events ?? [])
    .filter((e) => [...incoming, ...outgoing].some((c) => c.chain_id === e.chain_id))
    .sort((a, b) => Date.parse(b.propagated_at) - Date.parse(a.propagated_at))
  async function copyId(value: string) {
    try {
      await navigator.clipboard.writeText(value)
    } catch {
      const input = document.createElement('input')
      input.value = value
      document.body.append(input)
      input.select()
      document.execCommand('copy')
      input.remove()
    }
  }
  return (
    <>
      <Panel title="Connections">
        {[
          ['Outgoing', outgoing],
          ['Incoming', incoming],
        ].map((pair) => {
          const [title, items] = pair as [string, Chain[]]
          return (
            <div key={title}>
              <h3>{title}</h3>
              {items.length === 0 ? (
                <p>None</p>
              ) : (
                items.map((c) => (
                  <p key={c.chain_id}>
                    <strong>
                      {spaces.find((s) => s.id === c.source_space_id)?.config.name} → {c.target_name}
                    </strong>
                    <br />
                    {Object.entries(c.factor_mapping)
                      .map(([from, to]) => formatFactorName(from) + ' → ' + formatFactorName(to))
                      .join(', ')}
                  </p>
                ))
              )}
            </div>
          )
        })}
      </Panel>
      <Panel title="Propagation log">
        {r.rows.some((row) => row.error) && <Failure retry={r.retry} />}
        {r.loading ? (
          <LoadingSkeleton variant="table" />
        ) : events.length ? (
          <ul className="rows">
            {events.map((e) => (
              <li key={e.chain_id + e.receipt_id}>
                <time>{stamp(e.propagated_at)}</time>
                <span>{e.status}</span>
                <button
                  className="text-btn"
                  title={e.receipt_id}
                  aria-label={'Copy receipt ' + e.receipt_id}
                  onClick={() => void copyId(e.receipt_id)}
                >
                  <code>{e.receipt_id.slice(0, 8)}…</code>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p>No recent propagations.</p>
        )}
      </Panel>
    </>
  )
}
function useReadsForHistory(ids: string[]) {
  return useReads<{
    events: { chain_id: string; receipt_id: string; status: string; propagated_at: string }[]
  }>(ids.map((id) => spacePath(id) + '/chain/history'))
}
function Cohorts({ id }: { id: string }) {
  const r = useRead<{ alerts: CohortAlert[] }>(spacePath(id) + '/cohorts/alerts')
  const { spaces } = useTenant()
  const categories = spaces.find((s) => s.id === id)?.config.categories ?? []
  function readableSource(value: string) {
    if (categories.includes(value)) return value
    if (/^[0-9a-f]{8}-[0-9a-f-]{27,}$/i.test(value)) {
      const tail = Number(value.split('-').at(-1))
      return Number.isFinite(tail) ? `Category ${tail}` : 'Unresolved category'
    }
    const numeric = value.match(/(?:category|cat)?[-_ ]?(\d+)$/i)
    if (numeric) return categories[Number(numeric[1])] ?? `Category ${Number(numeric[1]) + 1}`
    return value
  }
  return (
    <Panel title="Cohort alerts">
      {r.error && <Failure retry={r.retry} />}
      {r.loading && <LoadingSkeleton variant="table" />}
      {r.data?.alerts.length === 0 && <p>No active alerts.</p>}
      <ul className="rows">
        {r.data?.alerts.map((a, i) => (
          <li key={i}>
            <strong>{readableSource(a.category || a.agent_id)}</strong>
            <span>{a.alert_type.replaceAll('_', ' ')}</span>
            <span>{alertDelta(a.alert_type, a.delta)}</span>
            <time>{stamp(a.detected_at)}</time>
          </li>
        ))}
      </ul>
    </Panel>
  )
}
import { EntityMemoryPanel } from './EntityMemoryPanel'

export function SpaceDetailPage() {
  const { id = '' } = useParams(),
    { hash } = useLocation(),
    { spaces } = useTenant()
  const space = spaces.find((s) => s.id === id)
  const chains = useChains(spaces)
  const linked = chains.chains.some((c) => c.source_space_id === id || c.target_space_id === id)
  const alerts = useRead<{ alerts: CohortAlert[] }>(space ? spacePath(id) + '/cohorts/alerts' : null)
  const tabs = [
    'overview',
    'decisions',
    'gate',
    'feedback',
    ...(linked || hash === '#chains' ? ['chains'] : []),
    'transfers',
    'entities',
    ...(alerts.data || hash === '#cohorts' ? ['cohorts'] : []),
  ]
  const tab = tabs.includes(hash.slice(1)) ? hash.slice(1) : 'overview'
  if (!space)
    return (
      <section className="message">
        <h1>Space not found</h1>
        <Link to="/">Back to dashboard</Link>
      </section>
    )
  return (
    <div className="product">
      <Link className="back" to="/">
        ← Back to dashboard
      </Link>
      <header className="page-heading">
        <h1>{space.config.name}</h1>
        <div className="button-row"><Range space={space} /><Link className="action" to={'/' + spacePath(id) + '/expert'}>Expert Panel</Link></div>
      </header>
      <nav className="space-tabs" aria-label="Space sections">
        {tabs.map((t) => (
          <Link key={t} to={'#' + t} aria-current={t === tab ? 'page' : undefined}>
            {t}
          </Link>
        ))}
      </nav>
      <ErrorBoundary key={id + tab}>
        {tab === 'overview' ? (
          <OverviewTab space={space} />
        ) : tab === 'gate' ? (
          <GateTab id={id} />
        ) : tab === 'decisions' ? (
          <Decisions space={space} />
        ) : tab === 'feedback' ? (
          <Feedback space={space} />
        ) : tab === 'entities' ? (
          <EntityMemoryPanel id={id} />
        ) : tab === 'chains' ? (
          <>
            {chains.failed && <Failure retry={chains.retry} />}
            <Chains id={id} spaces={spaces} chains={chains.chains} />
          </>
        ) : tab === 'cohorts' ? (
          <Cohorts id={id} />
        ) : (
          <Transfers space={space} spaces={spaces} />
        )}
      </ErrorBoundary>
    </div>
  )
}
