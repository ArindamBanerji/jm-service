import { useState, useEffect, useRef, type FormEvent } from 'react'
import { createPortal } from 'react-dom'
import { Link, useParams } from 'react-router-dom'
import { ApiError, useApi } from '../components/shared/ApiProvider'
import { ErrorBoundary } from '../components/shared/ErrorBoundary'
import { LoadingSkeleton } from '../components/shared/LoadingSkeleton'
import { GateStatusBadge } from '../components/shared/GateStatusBadge'
import { TierBadge } from '../components/shared/TierBadge'
import {
  detailPath,
  formatFactorName,
  fmt,
  percent,
  spacePath,
  stamp,
  useRead,
  useReader,
  useTenant,
  type Gates,
  type Point,
} from './data'
import { Failure, Meter, Panel } from './panels'
import {
  AccuracyChart,
  CorrectionHistory,
  CorrectionFailure,
  ImpactNumbers,
  useCorrections,
  type Impact,
} from './ExpertImpact'
import type { Space } from '../workspace'
import { ExpertiseWorkspace } from './ExpertiseWorkspace'
import { downloadCsv, exportFilename } from './exportCsv'
import '../styles/expert.css'

type Receipt = {
  receipt_id: string
  reference_id: string
  timestamp: string
  action: string
  tier: 'SHADOW' | 'PROPOSE' | 'ACT'
  category: string
  confidence: number
  entity_shifted?: boolean
  entity_count?: number | null
  uncertainty_score?: number | null
  factors?: Record<string, number>
}
const factors = (r: Receipt) =>
  Object.entries(r.factors ?? {}).sort(([a, x], [b, y]) => y - x || a.localeCompare(b))

function CorrectionForm({
  receipt,
  actions,
  busy,
  error,
  close,
  save,
}: {
  receipt: Receipt
  actions: string[]
  busy: boolean
  error: string
  close: () => void
  save: (action: string, reason: string) => void
}) {
  const [action, setAction] = useState(''),
    [reason, setReason] = useState('')
  const drawer = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const el = drawer.current!,
      trigger = document.activeElement
    // Keep the desktop queue accessible beside the drawer. On mobile it fills the viewport.
    const media = matchMedia('(max-width: 600px)')
    const show = () => {
      if (el.open) el.close()
      el.showModal()
      el.querySelector('select')?.focus()
    }
    show()
    media.addEventListener('change', show)
    return () => {
      media.removeEventListener('change', show)
      el.close()
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus()
    }
  }, [])
  function submit(e: FormEvent) {
    e.preventDefault()
    if (action && !busy) save(action, reason.trim())
  }
  return createPortal(
    <dialog
      ref={drawer}
      className="expert-drawer"
      aria-labelledby="edit-title"
      onCancel={(e) => {
        e.preventDefault()
        if (!busy) close()
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape' && !busy) {
          e.preventDefault()
          close()
        }
      }}
    >
      <header className="panel-head">
        <h2 id="edit-title">Correct decision</h2>
        <button
          type="button"
          disabled={busy}
          aria-label="Close correction"
          className="quiet"
          onClick={close}
        >
          ×
        </button>
      </header>
      <p>
        <strong>{receipt.reference_id}</strong> · {receipt.category}
      </p>
      <p>
        Recommended action <b>{receipt.action}</b>
      </p>
      <h3>Receipt factors</h3>
      <dl className="expert-factors">
        {factors(receipt).map(([k, v]) => (
          <div key={k}>
            <dt>{formatFactorName(k)}</dt>
            <dd>{fmt(v)}</dd>
          </div>
        ))}
      </dl>
      <form onSubmit={submit}>
        <label>
          Correct action
          <select required value={action} onChange={(e) => setAction(e.target.value)}>
            <option value="">Select an action</option>
            {actions
              .filter((a) => a !== receipt.action)
              .map((a) => (
                <option key={a}>{a}</option>
              ))}
          </select>
        </label>
        <label>
          Reason (optional)
          <textarea
            rows={4}
            maxLength={500}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
        {error && <p role="alert">{error}</p>}
        <button className="action" disabled={!action || busy}>
          Submit correction
        </button>
      </form>
    </dialog>,
    document.body
  )
}

function ReceiptCard({
  row,
  onConfirm,
  onEndorse,
  onCorrect,
  disabled,
  status,
}: {
  row: Receipt
  onConfirm: () => void
  onEndorse: () => void
  onCorrect: () => void
  disabled: boolean
  status?: string
}) {
  const factorValues = factors(row)
  const uncertainty = row.uncertainty_score
  const level = uncertainty == null ? 'Unknown' : uncertainty > 0.7 ? 'High' : uncertainty < 0.3 ? 'Low' : 'Medium'
  const tone = { High: 'danger', Medium: 'warning', Low: 'success', Unknown: 'neutral' }[level]
  return (
    <article className="expert-receipt" aria-label={row.reference_id}>
      <header>
        <span>{row.category}</span>
        <time dateTime={row.timestamp}>{stamp(row.timestamp)}</time>
      </header>
      <h3>{row.reference_id}</h3>
      {row.entity_shifted && <span className="pill danger">Entity quality shift</span>}
      {row.entity_count != null && row.entity_count < 10 && (
        <p className="cold-start-warning" role="status">This entity has few decisions — recommendations may change as more evidence accumulates.</p>
      )}
      <div className="recommendation">
        <span>Primary recommendation</span><strong>{row.action}</strong>
        <TierBadge tier={row.tier} />
        <span className={'pill ' + tone}>
          {uncertainty == null ? 'Uncertainty unavailable' : level + ' uncertainty · ' + percent(uncertainty)}
        </span>
      </div>
      <p>
        Confidence <b>{percent(row.confidence)}</b>
      </p>
      <dl className="expert-factors">
        {factorValues
          .slice(0, 3)
          .map(([k, v]) => (
            <div key={k}>
              <dt>{formatFactorName(k)}</dt>
              <dd>{fmt(v)}</dd>
            </div>
          ))}
      </dl>
      {status ? (
        <strong className="reviewed" role="status">
          {status}
        </strong>
      ) : (
        <footer>
          <button className="confirm-outcome" onClick={onConfirm} disabled={disabled}
            title="I observed that this action was actually taken and the outcome matches.">
            Confirm Outcome
          </button>
          <button className="endorse" onClick={onEndorse} disabled={disabled}
            title="I agree with the recommendation but have not yet observed the outcome.">
            Endorse
          </button>
          <button
            className="correct"
            onClick={onCorrect}
            disabled={disabled || !factorValues.length}
          >
            <span aria-hidden="true">✎</span> Correct
          </button>
          {!factorValues.length && <small>Correction requires factor values. Score this decision through the API first.</small>}
        </footer>
      )}
    </article>
  )
}

function Workspace({ space }: { space: Space }) {
  const { usage } = useTenant()
  const base = spacePath(space.id),
    { request } = useApi(),
    reader = useReader()
  const [page, setPage] = useState(0),
    [selected, select] = useState<Receipt>(),
    [done, setDone] = useState<{ row: Receipt; status: string }>()
  const [error, setError] = useState(''),
    [notice, setNotice] = useState(''),
    [busy, setBusy] = useState(false),
    [version, refreshHistory] = useState(0)
  const lock = useRef(false),
    observations = useRef(new Map<string, { id: string; at: string }>())
  const [sort, setSort] = useState('uncertainty')
  const path = (n: number, order = sort) => base + '/feedback/pending?sort=' + order + '&limit=10&offset=' + n * 10
  const queue = useRead<{ items: Receipt[]; has_more: boolean; budget_warning?: string }>(path(page))
  const gate = useRead<Gates>(base + '/gate'),
    stats = useRead<{ expert: Impact }>(base + '/feedback/stats?mine=true')
  const timeline = useRead<{ items: Point[] }>(base + '/dashboard/timeline'),
    history = useCorrections(base, version)
  const actions = space.config.actions ?? []
  function navigate(n: number, order = sort) {
    reader.invalidate(path(n, order))
    setSort(order)
    setPage(n)
    setDone(undefined)
    setError('')
    setNotice('')
    select(undefined)
  }
  function refresh() {
    reader.invalidate(path(0, 'uncertainty'))
    reader.invalidate(path(0, 'newest'))
    queue.retry()
    gate.retry()
    stats.retry()
    timeline.retry()
    refreshHistory((n) => n + 1)
    reader.invalidate(base + '/feedback/history')
    reader.invalidate(base + '/feedback/stats')
    reader.invalidate(base + '/dashboard?summary_only=true')
    reader.invalidate(base + '/accuracy-history')
  }
  async function review(row: Receipt, correction?: { action: string; reason: string }) {
    if (lock.current) return
    lock.current = true
    setBusy(true)
    setError('')
    setNotice('')
    try {
      if (correction) {
        const result = await request<{ applied: boolean }>(base + '/feedback', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            receipt_id: row.receipt_id,
            correct_action: correction.action,
            queue_review: true,
            ...(correction.reason ? { reason: correction.reason } : {}),
          }),
        })
        setNotice(
          result.applied
            ? 'Correction recorded and applied.'
            : 'Correction recorded. This will improve future scoring after the gate opens.'
        )
      } else {
        const evidence = observations.current.get(row.receipt_id) ?? {
          id: crypto.randomUUID(),
          at: new Date().toISOString(),
        }
        observations.current.set(row.receipt_id, evidence)
        const result = await request<{ verdict: string }>(base + '/verify?pending_review=true', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'Idempotency-Key': evidence.id },
          body: JSON.stringify({
            receipt_id: row.receipt_id,
            evidence_id: evidence.id,
            observed_at: evidence.at,
            executed_action: row.action,
          }),
        })
        observations.current.delete(row.receipt_id)
        if (result.verdict === 'NO_LABEL') {
          setNotice('Observation recorded. A final outcome is still pending.')
          refresh()
          return
        }
        setNotice('Observed outcome recorded.')
      }
      setDone({ row, status: 'Reviewed' })
      select(undefined)
      refresh()
    } catch (e) {
      if (!correction && e instanceof ApiError && [400, 403, 409, 422].includes(e.status))
        observations.current.delete(row.receipt_id)
      if (
        e instanceof ApiError &&
        e.status === 409 &&
        (!e.detail || /already|final judgment|conflicting evidence replay/i.test(e.detail))
      ) {
        setDone({ row, status: 'Already reviewed' })
        select(undefined)
        refresh()
      } else
        setError(
          e instanceof ApiError && e.status === 403
            ? 'Your key does not have permission to save this review.'
            : 'Review could not be saved. Please try again.'
        )
    } finally {
      lock.current = false
      setBusy(false)
    }
  }
  function correct(row: Receipt) {
    setError('')
    select(row)
  }
  function exportQueue() {
    downloadCsv(exportFilename(space.config.name, 'queue'), queue.data?.items ?? [])
  }
  return (
    <div className="product expert">
      <Link className="back" to={detailPath(space.id)}>
        ← Back to {space.config.name}
      </Link>
      <header className="page-heading">
        <h1>Expert Panel</h1>
        <span className="range">{space.config.name}</span>
      </header>
      {notice && (
        <div className="expert-notice" role="status">
          {notice}
          <button className="quiet" aria-label="Dismiss notification" onClick={() => setNotice('')}>
            ×
          </button>
        </div>
      )}
      <div className="expert-columns">
        <ErrorBoundary>
          <Panel title="Pending review queue" tools={<button className="quiet" onClick={exportQueue}>Export Queue (CSV)</button>}>
            <label className="queue-sort">
              Review order
              <select value={sort} disabled={busy} onChange={(event) => navigate(0, event.target.value)}>
                <option value="uncertainty">Sort by uncertainty</option>
                <option value="newest">Sort by newest</option>
                <option value="oldest">Sort by oldest</option>
              </select>
            </label>
            {queue.data?.budget_warning && <p role="status" className="budget-warning">{queue.data.budget_warning}</p>}
            {error && !selected && <p role="alert">{error}</p>}
            {done && (
              <ReceiptCard
                row={done.row}
                status={done.status}
                disabled
                onConfirm={() => {}}
                onEndorse={() => {}}
                onCorrect={() => {}}
              />
            )}
            {queue.error ? (
              <Failure retry={queue.retry} />
            ) : queue.loading ? (
              <LoadingSkeleton variant="card" />
            ) : (
              <div className="expert-cards">
                {queue.data?.items
                  .filter((r) => r.receipt_id !== done?.row.receipt_id)
                  .map((row) => (
                    <ReceiptCard
                      key={row.receipt_id}
                      row={row}
                      disabled={busy}
                      onConfirm={() => void review(row)}
                      onEndorse={() => setNotice('Use Confirm Outcome after observing the actual result.')}
                      onCorrect={() => correct(row)}
                    />
                  ))}
              </div>
            )}
            {queue.data?.items.length === 0 && (
              <p>{page ? 'No more pending decisions.' : <>No pending decisions in this space. Score decisions via the API — they'll appear here for expert review, ordered by uncertainty. <a href="/jm/docs">API docs →</a></>}</p>
            )}
            {(page > 0 || queue.data?.has_more) && (
              <footer className="pager">
                <button className="quiet" disabled={!page || busy} onClick={() => navigate(page - 1)}>
                  Previous
                </button>
                <span>Page {page + 1}</span>
                <button
                  className="quiet"
                  disabled={!queue.data?.has_more || busy}
                  onClick={() => navigate(page + 1)}
                >
                  Next
                </button>
              </footer>
            )}
          </Panel>
        </ErrorBoundary>
        <aside>
          <ErrorBoundary>
            <Panel title="Category gates">
              {gate.loading && <LoadingSkeleton variant="card" />}
              {gate.error && <Failure retry={gate.retry} />}
              {gate.data?.categories.map((g) => (
                <article className="expert-gate" key={g.category}>
                  <header className="panel-head">
                    <h3>{g.category}</h3>
                    <GateStatusBadge status={g.status} />
                  </header>
                  <Meter gate={g} />
                  <p>
                    {fmt(g.verified)} verified · {percent(g.q)} accuracy · Signal {g.signal.toFixed(2)} · Threshold {g.theta?.toFixed(2) ?? '—'} · Alpha {g.alpha.toFixed(2)} · q {g.q?.toFixed(2) ?? '—'}
                  </p>
                  <p>
                    {g.status === 'OPEN'
                      ? 'Your corrections are actively improving scoring in ' + g.category + '.'
                      : g.verified < 20
                      ? 'The system needs at least ' +
                        (20 - g.verified) +
                        ' more verified decisions in ' +
                        g.category +
                        ' before corrections can take effect.'
                      : 'The verification minimum is met. Corrections wait until the category gate opens.'}
                  </p>
                </article>
              ))}
            </Panel>
          </ErrorBoundary>
        </aside>
      </div>
      {usage?.plan && ['business', 'enterprise'].includes(usage.plan) && <ErrorBoundary>
        <ExpertiseWorkspace base={base} actions={actions} revision={version}/>
      </ErrorBoundary>}
      <ErrorBoundary>
        <CorrectionHistory history={history} actions={actions} />
      </ErrorBoundary>
      <ErrorBoundary>
        <Panel title="Correction impact">
          {stats.loading ? (
            <LoadingSkeleton variant="card" />
          ) : stats.error ? (
            <CorrectionFailure error={stats.error} retry={stats.retry} />
          ) : stats.data?.expert ? (
            <ImpactNumbers impact={stats.data.expert} />
          ) : (
            <p>Personal impact is unavailable.</p>
          )}
          <h3>Accuracy over time</h3>
          {timeline.error ? (
            <CorrectionFailure error={timeline.error} retry={timeline.retry} />
          ) : timeline.loading ? (
            <LoadingSkeleton variant="chart" />
          ) : (
            timeline.data && (
              <AccuracyChart points={timeline.data.items} corrections={history.items ?? []} />
            )
          )}
        </Panel>
      </ErrorBoundary>
      {selected && (
        <CorrectionForm
          key={selected.receipt_id}
          receipt={selected}
          actions={actions}
          busy={busy}
          error={error}
          close={() => {
            select(undefined)
            setError('')
          }}
          save={(action, reason) => void review(selected, { action, reason })}
        />
      )}
    </div>
  )
}

export function ExpertPanelPage() {
  const { id } = useParams(),
    { spaces } = useTenant(),
    space = spaces.find((s) => s.id === id)
  if (space) return <Workspace key={space.id} space={space} />
  return (
    <div className="product">
      <header className="page-heading">
        <h1>Expert Panel</h1>
      </header>
      <Panel title={id ? 'Space not found' : 'Select a space to review'}>
        <ul className="rows">
          {spaces.map((s) => (
            <li key={s.id}>
              <Link to={detailPath(s.id) + '/expert'}>{s.config.name}</Link>
            </li>
          ))}
        </ul>
      </Panel>
    </div>
  )
}
