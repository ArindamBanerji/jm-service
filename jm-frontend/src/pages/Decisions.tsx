import { Fragment, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import type { Space } from '../workspace'
import { ApiError } from '../components/shared/ApiProvider'
import { LoadingSkeleton } from '../components/shared/LoadingSkeleton'
import { TierBadge } from '../components/shared/TierBadge'
import { EntityMemoryProvenance } from '../components/shared/EntityMemoryProvenance'
import {
  detailPath,
  formatFactorName,
  fmt,
  percent,
  spacePath,
  stamp,
  useRead,
  useReader,
  type Ledger,
  type Overview,
  type RecordEvent,
} from './data'
import { Panel, Failure } from './panels'

type Recent = {
  items: {
    receipt_id: string
    reference_id: string
    timestamp: string
    category: string
    action: string
  }[]
}
function belongsToRagasRun(tags: string[] = [], run: string) {
  const frameworks = tags.filter(t => t.startsWith('framework-') || t.startsWith('framework:'))
  const runs = tags.filter(t => (t.startsWith('run-') || t.startsWith('run:')) && t.length > 4)
  return frameworks.length > 0 && frameworks.every(t => t.slice(10) === 'ragas') &&
    runs.length > 0 && runs.every(t => t.slice(4) === run)
}

export function Decisions({ space, ragasRun }: { space: Space; ragasRun?: string | null }) {
  const reader = useReader(),
    base = spacePath(space.id)
  const summary = useRead<Overview>(base + '/dashboard?summary_only=true')
  const [category, categoryTo] = useState(''),
    [tier, tierTo] = useState(''),
    [from, fromTo] = useState(''),
    [until, untilTo] = useState('')
  const [page, pageTo] = useState(0),
    [attempt, retry] = useState(0),
    [expanded, expand] = useState(''),
    [copy, setCopy] = useState('')
  const [view, setView] = useState<{ rows: RecordEvent[]; more: boolean; limited: boolean }>()
  const [error, setError] = useState<Error>()
  useEffect(() => {
    let current = true
    setView(undefined)
    setError(undefined)
    expand('')
    setCopy('')
    async function load() {
      let cursor: string | null = null,
        limited = false
      const matches: RecordEvent[] = []
      const seen = new Set<string>()
      do {
        let items: RecordEvent[]
        const path =
          base +
          '/ledger?newest_first=true&limit=100' +
          (cursor ? '&cursor=' + encodeURIComponent(cursor) : '')
        try {
          const batch: Ledger = await reader.read(path)
          items = batch.items
          cursor = batch.next_cursor
          if (cursor && seen.has(cursor)) throw Error('Repeated ledger cursor')
          if (cursor) seen.add(cursor)
        } catch (e) {
          if (ragasRun || !(e instanceof ApiError) || ![403, 404].includes(e.status) || cursor) throw e
          const recent = await reader.read<Recent>(
            'dashboard/recent-decisions?space_id=' + encodeURIComponent(space.id) + '&limit=100'
          )
          items = recent.items.map((r) => ({
            event_id: r.receipt_id,
            kind: 'score',
            at: r.timestamp,
            reference_id: r.reference_id,
            data: r,
          }))
          limited = true
          cursor = null
        }
        if (!current) return
        matches.push(
          ...items.filter(
            (e) =>
              e.kind === 'score' &&
              (!ragasRun || belongsToRagasRun(e.reference_tags, ragasRun)) &&
              (!category || e.data.category === category) &&
              (!tier || (e.data.tier || 'SHADOW') === tier) &&
              (!from || e.at.slice(0, 10) >= from) &&
              (!until || e.at.slice(0, 10) <= until)
          )
        )
      } while (cursor && matches.length <= (page + 1) * 20)
      if (current)
        setView({
          rows: matches.slice(page * 20, (page + 1) * 20),
          more: matches.length > (page + 1) * 20,
          limited,
        })
    }
    load().catch((e) => {
      if (current) setError(e)
    })
    return () => {
      current = false
    }
  }, [base, space.id, ragasRun, page, category, tier, from, until, reader, attempt])
  function filter(set: (s: string) => void, value: string) {
    set(value)
    pageTo(0)
  }
  async function copyId(id: string) {
    try {
      await navigator.clipboard.writeText(id)
      setCopy('Receipt ID copied')
    } catch {
      setCopy(id)
    }
  }
  return (
    <Panel title="Decisions">
      <div className="filters">
        <label>
          Category
          <select value={category} onChange={(e) => filter(categoryTo, e.target.value)}>
            <option value="">All categories</option>
            {space.config.categories?.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
        <label>
          Tier
          <select value={tier} onChange={(e) => filter(tierTo, e.target.value)}>
            <option value="">All tiers</option>
            {['SHADOW', 'PROPOSE', 'ACT', 'ADVISORY'].map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
        </label>
        <label>
          From (UTC)
          <input
            type="date"
            value={from}
            max={until || undefined}
            onChange={(e) => filter(fromTo, e.target.value)}
          />
        </label>
        <label>
          Through (UTC)
          <input
            type="date"
            value={until}
            min={from || undefined}
            onChange={(e) => filter(untilTo, e.target.value)}
          />
        </label>
      </div>
      {error ? (
        <Failure retry={() => retry((i) => i + 1)} />
      ) : !view ? (
        <LoadingSkeleton variant="table" />
      ) : (
        <>
          {view.limited && (
            <p className="minor">Recent decisions only. Full receipt details require ledger access.</p>
          )}
          {view.rows.length === 0 ? (
            <p>
              {ragasRun || category || tier || from || until ? (
                'No matching decisions.'
              ) : (
                <>
                  No decisions yet. Score your first decision via the API or{' '}
                  <Link to={detailPath(space.id) + '/expert'}>Expert Panel</Link>.
                </>
              )}
            </p>
          ) : (
            <div className="scroll-table">
              <table>
                <thead>
                  <tr>
                    {[
                      'Timestamp',
                      'Reference',
                      'Category',
                      'Recommended action',
                      'Tier',
                      'Receipt ID',
                    ].map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {view.rows.map((row) => {
                    const d = row.data,
                      open = expanded === d.receipt_id
                    return (
                      <Fragment key={row.event_id}>
                        <tr className="expandable" onClick={() => expand(open ? '' : d.receipt_id)}>
                          <td>{stamp(row.at)}</td>
                          <td>
                            <button className="text-btn" aria-expanded={open}>
                              {row.reference_id}
                            </button>
                          </td>
                          <td>{d.category}</td>
                          <td>{d.action}</td>
                          <td>{<TierBadge tier={d.tier || 'SHADOW'} />}</td>
                          <td>
                            <code title={d.receipt_id}>{d.receipt_id.slice(0, 8)}…</code>{' '}
                            <button
                              className="quiet"
                              aria-label={'Copy receipt ' + d.receipt_id}
                              onClick={(e) => {
                                e.stopPropagation()
                                void copyId(d.receipt_id)
                              }}
                            >
                              Copy
                            </button>
                          </td>
                        </tr>
                        {open && (
                          <tr>
                            <td colSpan={6}>
                              <div className="receipt-detail">
                                <strong>Factors</strong>
                                <p>
                                  {row.factors
                                    ?.map(
                                      (v, i) =>
                                        formatFactorName(space.config.factors?.[i] ?? 'Factor ' + (i + 1)) + ' ' + fmt(v)
                                    )
                                    .join(' · ') || 'Unavailable'}
                                </p>
                                <strong>Ranked actions</strong>
                                {d.ranked?.map((a) => (
                                  <p key={a.action}>
                                    {a.action} · distance {fmt(a.distance)} · probability{' '}
                                    {percent(a.probability)}
                                  </p>
                                 )) ?? <p>Unavailable</p>}
                                {!view.limited && <EntityMemoryProvenance snapshot={d} spaceVerified={summary.data?.verified} />}
                              </div>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
          <footer className="pager">
            <button className="quiet" disabled={page === 0} onClick={() => pageTo(page - 1)}>
              Previous
            </button>
            <span>Page {page + 1}</span>
            <button className="quiet" disabled={!view.more} onClick={() => pageTo(page + 1)}>
              Next
            </button>
          </footer>
        </>
      )}
      <small role="status">{copy}</small>
    </Panel>
  )
}
