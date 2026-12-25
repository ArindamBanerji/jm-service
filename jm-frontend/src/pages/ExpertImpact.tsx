import { useCallback, useEffect, useRef, useState } from 'react'
import { useApi } from '../components/shared/ApiProvider'
import { LoadingSkeleton } from '../components/shared/LoadingSkeleton'
import { Failure, Panel } from './panels'
import { fmt, percent, stamp, type Point } from './data'

export type Correction = {
  event_id: string
  receipt_id: string
  reference_id: string
  category: string
  original_action: string
  preferred_action: string
  created_at: string
  reason: string | null
}
export type Impact = {
  submitted: number
  changed: number
  categories_influenced: number
  shifts: Record<string, number>
}

// Read once for both history and correction markers. Pages are scoped to the admitted reviewer.
export function useCorrections(base: string, version: number) {
  const { request } = useApi()
  const [items, setItems] = useState<Correction[]>(),
    [error, setError] = useState(false),
    [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    setError(false)
    async function load() {
      const rows = new Map<string, Correction>()
      for (let offset = 0; ; offset += 100) {
        const batch = await request<{ items: Correction[]; has_more: boolean }>(
          base + '/feedback/history?mine=true&limit=100&offset=' + offset,
          { signal: controller.signal }
        )
        if (typeof batch.has_more !== 'boolean') throw Error('Personal history is unavailable')
        for (const event of batch.items) rows.set(event.event_id, event)
        if (!batch.has_more) break
      }
      if (!controller.signal.aborted) setItems([...rows.values()])
    }
    load().catch(() => {
      if (!controller.signal.aborted) setError(true)
    })
    return () => controller.abort()
  }, [base, request, version, attempt])
  const retry = useCallback(() => setAttempt(n => n + 1), [])
  return { items, error, retry }
}

export function CorrectionFailure({ retry, error }: { retry: () => void; error: Error | boolean }) {
  const timer = useRef<number>()
  useEffect(() => {
    timer.current = window.setTimeout(retry, 5000)
    return () => window.clearTimeout(timer.current)
  }, [retry, error])
  return <Failure retry={() => { window.clearTimeout(timer.current); retry() }} text="Data unavailable — retrying…"/>
}

const columns = {
  created_at: 'Date',
  reference_id: 'Reference',
  original_action: 'Original action',
  preferred_action: 'Corrected action',
  receipt_id: 'Receipt ID',
} as const
type Column = keyof typeof columns
export function CorrectionHistory({
  history,
  actions,
}: {
  history: ReturnType<typeof useCorrections>
  actions: string[]
}) {
  const [from, setFrom] = useState(''),
    [until, setUntil] = useState(''),
    [action, setAction] = useState('')
  const [sort, setSort] = useState<Column>('created_at'),
    [asc, setAsc] = useState(false),
    [page, setPage] = useState(0)
  const filtered = (history.items ?? [])
    .filter(
      (row) =>
        (!action || action === row.preferred_action) &&
        (!from || row.created_at.slice(0, 10) >= from) &&
        (!until || row.created_at.slice(0, 10) <= until)
    )
    .sort(
      (a, b) =>
        (sort === 'created_at'
          ? Date.parse(a[sort]) - Date.parse(b[sort])
          : a[sort].localeCompare(b[sort])) * (asc ? 1 : -1)
    )
  function order(col: Column) {
    setAsc(col === sort ? !asc : col !== 'created_at')
    setSort(col)
    setPage(0)
  }
  return (
    <Panel title="My corrections">
      <div className="filters" onChange={() => setPage(0)}>
        <label>
          From (UTC)
          <input
            type="date"
            value={from}
            max={until || undefined}
            onChange={(e) => setFrom(e.target.value)}
          />
        </label>
        <label>
          Through (UTC)
          <input
            type="date"
            value={until}
            min={from || undefined}
            onChange={(e) => setUntil(e.target.value)}
          />
        </label>
        <label>
          Corrected action
          <select value={action} onChange={(e) => setAction(e.target.value)}>
            <option value="">All actions</option>
            {actions.map((a) => (
              <option key={a}>{a}</option>
            ))}
          </select>
        </label>
      </div>
      {history.error ? (
        <CorrectionFailure error={history.error} retry={history.retry} />
      ) : !history.items ? (
        <LoadingSkeleton variant="table" />
      ) : !history.items.length ? (
        <p>No corrections yet. Review decisions above to start teaching the system.</p>
      ) : !filtered.length ? (
        <p>No matching corrections.</p>
      ) : (
        <>
          <div className="scroll-table">
            <table>
              <thead>
                <tr>
                  {(Object.keys(columns) as Column[]).map((c) => (
                    <th key={c} aria-sort={c === sort ? (asc ? 'ascending' : 'descending') : 'none'}>
                      <button className="text-btn" onClick={() => order(c)}>
                        {columns[c]}
                        {c === sort ? (asc ? ' ↑' : ' ↓') : ''}
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {filtered.slice(page * 20, page * 20 + 20).map((r) => (
                  <tr key={r.event_id}>
                    <td>{stamp(r.created_at)}</td>
                    <th scope="row">{r.reference_id}</th>
                    <td>{r.original_action}</td>
                    <td>{r.preferred_action}</td>
                    <td>
                      <code>{r.receipt_id}</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {filtered.length > 20 && (
            <footer className="pager">
              <button className="quiet" disabled={!page} onClick={() => setPage(page - 1)}>
                Previous
              </button>
              <span>Page {page + 1}</span>
              <button
                className="quiet"
                disabled={(page + 1) * 20 >= filtered.length}
                onClick={() => setPage(page + 1)}
              >
                Next
              </button>
            </footer>
          )}
        </>
      )}
    </Panel>
  )
}

export function AccuracyChart({ points, corrections }: { points: Point[]; corrections: Correction[] }) {
  const samples = points
    .filter((p) => p.running_accuracy != null)
    .map((p) => ({ t: Date.parse(p.timestamp), q: p.running_accuracy! }))
    .sort((a, b) => a.t - b.t)
  if (!samples.length) return <p>Accuracy will appear after a verified outcome.</p>
  const start = samples[0].t,
    markers = corrections.map((c) => ({ c, t: Date.parse(c.created_at) })).filter((m) => m.t >= start)
  const end = markers.reduce((max, m) => Math.max(max, m.t), samples[samples.length - 1].t)
  const x = (t: number) => 42 + (535 * (t - start)) / Math.max(1, end - start),
    y = (q: number) => 106 - 90 * q
  return (
    <figure className="expert-chart">
      <svg viewBox="0 0 590 124" role="img" aria-label="Verified accuracy with correction events">
        {[0, 0.5, 1].map((q) => (
          <g key={q}>
            <line className="gridline" x1="42" x2="578" y1={y(q)} y2={y(q)} />
            <text x="0" y={y(q) + 4}>
              {percent(q)}
            </text>
          </g>
        ))}
        <g className="signal-line">
          <path d={samples.map((p, i) => (i ? 'L' : 'M') + x(p.t) + ' ' + y(p.q)).join(' ')} />
          {samples.map((p, i) => (
            <circle key={i} cx={x(p.t)} cy={y(p.q)} r="2" />
          ))}
        </g>
        {markers.map(({ c, t }) => (
          <circle className="correction-dot" key={c.event_id} cx={x(t)} cy={y(1)} r="3.5">
            <title>
              {c.reference_id} · {stamp(c.created_at)}
            </title>
          </circle>
        ))}
      </svg>
      <figcaption>
        Verified accuracy · <span className="marker-key">●</span> Your corrections ·{' '}
        {stamp(new Date(start).toISOString())} – {stamp(new Date(end).toISOString())}
      </figcaption>
    </figure>
  )
}

export function ImpactNumbers({ impact }: { impact: Impact }) {
  return (
    <>
      <dl className="metrics expert-metrics">
        {Object.entries({
          'Corrections submitted': fmt(impact.submitted),
          'Acceptance rate': impact.submitted ? percent(impact.changed / impact.submitted) : '—',
          'Categories influenced': fmt(impact.categories_influenced),
        }).map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {impact.submitted > 0 && (
        <small>
          {impact.changed} of {impact.submitted} corrections changed scoring.
        </small>
      )}
      {Object.entries(impact.shifts)
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([action, shift]) => (
          <p key={action} className="expert-shift">
            {shift === 0
              ? 'Measured corrections left the probability of ' + action + ' unchanged.'
              : 'Your corrections shifted scoring by ' +
                fmt(Math.abs(shift) * 100) +
                ' percentage points ' +
                (shift > 0 ? 'toward ' : 'away from ') +
                action +
                ' on average.'}
          </p>
        ))}
    </>
  )
}
