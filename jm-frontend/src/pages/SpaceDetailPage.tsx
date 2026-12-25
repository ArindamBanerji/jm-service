import { useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { useApi } from '../components/shared/ApiProvider'
import { GateStatusBadge } from '../components/shared/GateStatusBadge'
import { AccuracyHistoryChart } from '../components/shared/AccuracyHistoryChart'
import { LearnedVsCold } from '../components/shared/LearnedVsCold'
import { LoadingSkeleton } from '../components/shared/LoadingSkeleton'
import { ErrorBoundary } from '../components/shared/ErrorBoundary'
import type { Space } from '../workspace'
import { Accuracy, Failure, Meter, Panel, Range } from './panels'
import {
  detailPath,
  chainRedesignMessage,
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
  type RecordEvent,
} from './data'
import { Decisions } from './Decisions'
import { Feedback, Transfers } from './SpaceActions'
import { alertDelta } from './data'
import type { CohortAlert } from '../workspace'
import { downloadCsv, downloadCsvText, exportFilename, type CsvRow } from './exportCsv'

function Chart({ points }: { points: Point[] }) {
  const ordered = [...points].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp))
  const series = [ordered.map((p) => p.signal), ordered.map((p) => p.theta_min)]
  const max = Math.max(1, ...series.flatMap((s) => s.map((v) => v ?? 0)))
  if (!series.some((s) => s.some((n) => n != null)))
    return <p className="minor">No measured history yet.</p>
  const times = ordered.map((p) => Date.parse(p.timestamp))
  const first = new Date(times[0]), last = new Date(times[times.length - 1])
  const sameDay = first.toISOString().slice(0, 10) === last.toISOString().slice(0, 10)
  const start = sameDay ? Date.UTC(first.getUTCFullYear(), first.getUTCMonth(), first.getUTCDate()) : first.getTime()
  const end = sameDay ? start + 86400000 : last.getTime()
  const x = (i: number) => 8 + 484 * (times[i] - start) / (end - start)
  const date = new Intl.DateTimeFormat(undefined, {dateStyle: 'medium', timeZone: 'UTC'})
  const windowLabel = sameDay ? date.format(first) + ' · 00:00–24:00 UTC' : date.formatRange(first, last) + ' UTC'
  const y = (n: number) => 94 - (84 * n) / max
  return (
    <figure className="chart">
      <svg
        role="img"
        aria-label="Signal and threshold over time"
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
                      {stamp(ordered[i].timestamp)} · {n.toFixed(2)}
                    </title>
                  </circle>
                )
            )}
          </g>
        ))}
      </svg>
      <figcaption>
        Signal ━ {ordered.at(-1)?.signal?.toFixed(2) ?? '—'}   Threshold ┄ {ordered.at(-1)?.theta_min?.toFixed(2) ?? '—'} · {windowLabel}
      </figcaption>
    </figure>
  )
}
type GateChange = {
  category: string
  status: 'OPEN' | 'CLOSED'
  at: string
  verified: number | null
  accuracy: number | null
}
const sevenDays = 7 * 24 * 60 * 60 * 1000
function recentGateChanges(points: Point[], now = Date.now()): GateChange[] {
  const ordered = [...points]
    .filter((point) => point.gate_status && Number.isFinite(Date.parse(point.timestamp)))
    .sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp))
  const previous = new Map<string, 'OPEN' | 'CLOSED'>()
  const verifiedByCategory = new Map<string, number>()
  const changes: GateChange[] = []
  for (const point of ordered) {
    if (typeof point.verified === 'boolean' && point.verified)
      verifiedByCategory.set(point.category, (verifiedByCategory.get(point.category) ?? 0) + 1)
    const status = point.gate_status!
    const prior = previous.get(point.category)
    if (prior && prior !== status && now - Date.parse(point.timestamp) <= sevenDays && now >= Date.parse(point.timestamp)) {
      changes.push({
        category: point.category,
        status,
        at: point.timestamp,
        verified: typeof point.verified_count === 'number'
          ? point.verified_count
          : typeof point.verified === 'number'
            ? point.verified
            : verifiedByCategory.get(point.category) ?? null,
        accuracy: point.accuracy ?? point.running_accuracy,
      })
    }
    previous.set(point.category, status)
  }
  return changes.sort((a, b) => Date.parse(b.at) - Date.parse(a.at)).slice(0, 3)
}
function ageLabel(at: string, now = Date.now()) {
  const days = Math.max(0, Math.floor((now - Date.parse(at)) / (24 * 60 * 60 * 1000)))
  return days === 0 ? 'today' : days === 1 ? '1 day ago' : days + ' days ago'
}
function GateChanges({ points }: { points: Point[] }) {
  const changes = recentGateChanges(points)
  if (!changes.length) return null
  return (
    <Panel title="Recent gate changes">
      <ul className="gate-changes">
        {changes.map((change) => {
          const accuracy = change.accuracy == null ? 'accuracy unavailable' : Math.round(change.accuracy * 100) + '%'
          return (
            <li key={change.category + change.at} className={'gate-change ' + change.status.toLowerCase()}>
              {change.status === 'OPEN'
                ? `✓ ${change.category} earned automation — ${change.verified == null ? '' : fmt(change.verified) + ' verified, '}${accuracy === 'accuracy unavailable' ? accuracy : accuracy + ' accuracy'} (${ageLabel(change.at)})`
                : `⚠ ${change.category} paused automation — ${accuracy === 'accuracy unavailable' ? accuracy : 'accuracy dropped to ' + accuracy} (${ageLabel(change.at)})`}
            </li>
          )
        })}
      </ul>
    </Panel>
  )
}
const demoFactorLabels = ['documentation_quality', 'supplier_history', 'amount_variance', 'approval_pattern', 'timing_risk', 'compliance_score']
function OverviewTab({ space, plan }: { space: Space; plan?: string | null }) {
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
            Factors: cfg.factors?.map(factor => {
              const match = cfg.name === 'enterprise-brain-demo' && /^factor[ _]([1-6])$/i.exec(factor)
              return formatFactorName(match ? demoFactorLabels[Number(match[1]) - 1] : factor)
            }).join(', '),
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
        <AccuracyHistoryChart spaceId={space.id} />
      </Panel>
      <LearnedVsCold spaceId={space.id} plan={plan} />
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
      <GateChanges points={points} />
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
  const verificationFloor = 20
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
            {(() => {
              const ratio = Math.min(1, Math.max(0, g.verified / verificationFloor))
              const tone = ratio < 0.5 ? 'amber' : ratio < 1 ? 'yellow-green' : 'green'
              const open = g.status === 'OPEN' || ratio >= 1
              return <div className="gate-progress">
                <progress className={'gate-progress-bar ' + tone} value={ratio} max={1} aria-label={g.category + ' verification progress'} />
                <strong>{open ? `Gate open — ${fmt(g.verified)} verified` : `${fmt(g.verified)} / ${verificationFloor} verified`}</strong>
                <small>{open
                  ? 'Conservation gate open — new verifications update scoring'
                  : `Need ${verificationFloor - g.verified} more verified outcomes in this category to unlock learning`}</small>
              </div>
            })()}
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
                {g.verified < verificationFloor
                  ? 'Needs at least ' + (verificationFloor - g.verified) + ' more verifications.'
                  : 'Verification floor met. Gate remains closed.'}
              </small>
            )}
          </article>
        ))}
      </div>
    </Panel>
  )
}

type ExportChoice = 'decisions' | 'verifications' | 'corrections'
function ExportControls({ space }: { space: Space }) {
  const { apiKey, baseUrl, request } = useApi()
  const [choice, setChoice] = useState<ExportChoice>('decisions')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function exportData() {
    setBusy(true)
    setError('')
    try {
      const filename = exportFilename(space.config.name, choice)
      if (choice === 'decisions') {
        const response = await fetch(`${baseUrl}/${spacePath(space.id)}/export?format=csv`, {
          headers: { 'X-API-Key': apiKey, Accept: 'text/csv' },
        })
        if (!response.ok) throw Error('Export failed (' + response.status + ')')
        downloadCsvText(filename, await response.text())
      } else if (choice === 'verifications') {
        const ledger = await request<{ items: RecordEvent[] }>(spacePath(space.id) + '/ledger?newest_first=true&limit=1000')
        const rows: CsvRow[] = ledger.items
          .filter((event) => event.kind === 'verification')
          .map((event) => ({ event_id: event.event_id, at: event.at, reference_id: event.reference_id, ...event.data }))
        downloadCsv(filename, rows)
      } else {
        const history = await request<{ items: CsvRow[] }>(spacePath(space.id) + '/feedback/history')
        downloadCsv(filename, history.items)
      }
    } catch (e) {
      setError('Export temporarily unavailable. Please retry.')
    } finally {
      setBusy(false)
    }
  }
  return <div className="export-controls">
    <label className="sr-only" htmlFor="space-export-type">Export type</label>
    <select id="space-export-type" aria-label="Export type" value={choice} disabled={busy} onChange={(e) => setChoice(e.target.value as ExportChoice)}>
      <option value="decisions">Decisions (CSV)</option>
      <option value="verifications">Verifications (CSV)</option>
      <option value="corrections">Expert Corrections (CSV)</option>
    </select>
    <button className="quiet" disabled={busy} onClick={() => void exportData()}>{busy ? 'Exporting…' : 'Export'}</button>
    {error && <span role="alert">{error}</span>}
  </div>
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
import { ExpertiseWorkspace } from './ExpertiseWorkspace'
import { DriftPanel } from './DriftPanel'

export function SpaceDetailPage({ section }: { section?: 'entities' }) {
  const { id = '' } = useParams(),
    { hash } = useLocation(),
    { spaces, usage } = useTenant()
  const space = spaces.find((s) => s.id === id)
  const hasPro = !!usage?.plan && ['pro', 'business', 'enterprise'].includes(usage.plan)
  const chains = useChains(hash === '#chains' ? spaces : [])
  const alerts = useRead<{ alerts: CohortAlert[] }>(space && hasPro ? spacePath(id) + '/cohorts/alerts' : null)
  const tabs = [
    'overview',
    'decisions',
    'gate',
    'feedback',
    'chains',
    'transfers',
    'entities',
    'drift',
    ...(usage?.plan && ['business', 'enterprise'].includes(usage.plan) ? ['scavenging'] : []),
    ...(alerts.data || hash === '#cohorts' ? ['cohorts'] : []),
  ]
  const tab = section ?? (tabs.includes(hash.slice(1)) ? hash.slice(1) : 'overview')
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
        <div className="button-row"><Range space={space} /><ExportControls space={space} /><Link className="action" to={'/' + spacePath(id) + '/expert'}>Expert Panel <span aria-hidden="true">→</span></Link></div>
      </header>
      <nav className="space-tabs" aria-label="Space sections">
        {tabs.map((t) => (
          <Link key={t} to={detailPath(id) + (t === 'entities' ? '/entities' : '#' + t)} aria-current={t === tab ? 'page' : undefined}>
            {t === 'entities' ? 'Entities' : t}
          </Link>
        ))}
      </nav>
      <ErrorBoundary key={id + tab}>
        {tab === 'overview' ? (
          <OverviewTab space={space} plan={usage?.plan} />
        ) : tab === 'gate' ? (
          <GateTab id={id} />
        ) : tab === 'decisions' ? (
          <Decisions space={space} />
        ) : tab === 'feedback' ? (
          <Feedback space={space} />
        ) : tab === 'drift' ? (
          <DriftPanel id={id}/>
        ) : tab === 'scavenging' ? (
          <><p>Extract candidate expertise from historical evidence and review each hint before using it.</p>
            <ExpertiseWorkspace base={spacePath(id)} actions={space.config.actions ?? []} revision={0}/></>
        ) : tab === 'entities' ? (
          <EntityMemoryPanel id={id} />
        ) : tab === 'chains' ? (
          <Panel title="Decision chaining">
            <p>{chainRedesignMessage}</p>
            {chains.loading ? <LoadingSkeleton variant="card" /> : chains.failed ? <Failure retry={chains.retry} /> :
              <Chains id={id} spaces={spaces} chains={chains.chains} />}
          </Panel>
        ) : tab === 'cohorts' ? (
          <Cohorts id={id} />
        ) : (
          <Transfers space={space} spaces={spaces} />
        )}
      </ErrorBoundary>
    </div>
  )
}
