import { useRef, useState, type FormEvent } from 'react'
import type { Space } from '../workspace'
import { ApiError, useApi } from '../components/shared/ApiProvider'
import { LoadingSkeleton } from '../components/shared/LoadingSkeleton'
import { GateStatusBadge } from '../components/shared/GateStatusBadge'
import { Failure, Modal, Panel } from './panels'
import { fmt, percent, spacePath, stamp, useRead, useReader } from './data'

function failure(e: unknown) {
  if (e instanceof ApiError)
    return e.status === 409
      ? 'The change conflicts with the current space state (409).'
      : e.status === 403
      ? 'This key or space does not permit this change (403).'
      : e.message
  return 'Data temporarily unavailable. Please try again.'
}
type FeedbackEvent = {
  event_id: string
  receipt_id: string
  feedback_type: string
  preferred_action: string
  rejected_action: string | null
  applied: boolean
  created_at: string
  score_before?: number
  score_after?: number
}
type Stats = {
  explicit_count: number
  implicit_count: number
  acceptance_rate?: number | null
  preference_updates_applied: number
}
export function Feedback({ space }: { space: Space }) {
  const base = spacePath(space.id) + '/feedback',
    { request } = useApi()
  const stats = useRead<Stats>(base + '/stats'),
    history = useRead<{ items: FeedbackEvent[] }>(base + '/history')
  const [modal, setModal] = useState(false),
    [receipt, setReceipt] = useState(''),
    [action, setAction] = useState('')
  const [message, setMessage] = useState(''),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false)
  const lock = useRef(false)
  async function submit(e: FormEvent) {
    e.preventDefault()
    if (lock.current) return
    lock.current = true
    setBusy(true)
    setError('')
    try {
      const result = await request<{ applied: boolean }>(base, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ receipt_id: receipt.trim(), correct_action: action }),
      })
      setModal(false)
      setReceipt('')
      setAction('')
      setMessage(result.applied ? 'Correction applied.' : 'Correction recorded.')
      stats.retry()
      history.retry()
    } catch (e) {
      setError(failure(e))
    } finally {
      lock.current = false
      setBusy(false)
    }
  }
  return (
    <Panel
      title="Feedback history"
      tools={
        <button
          className="action"
          onClick={() => {
            setModal(true)
            setError('')
            setMessage('')
          }}
        >
          Submit Correction
        </button>
      }
    >
      {stats.error && <Failure retry={stats.retry} />}{' '}
      {stats.loading && <LoadingSkeleton variant="card" />}
      {stats.data && (
        <dl className="metrics">
          <div>
            <dt>Total corrections</dt>
            <dd>{fmt(stats.data.explicit_count)}</dd>
          </div>
          <div>
            <dt>Acceptance rate</dt>
            <dd>
              {percent(
                stats.data.acceptance_rate ?? (stats.data.explicit_count > 0
                  ? stats.data.preference_updates_applied / stats.data.explicit_count
                  : null)
              )}
            </dd>
          </div>
          <div>
            <dt>Updates applied</dt>
            <dd>{fmt(stats.data.preference_updates_applied)}</dd>
          </div>
        </dl>
      )}
      <p role="status">{message}</p>
      {history.error && <Failure retry={history.retry} />}
      {history.loading && <LoadingSkeleton variant="table" />}
      {history.data &&
        (history.data.items.length ? (
          <div className="scroll-table">
            <table>
              <thead>
                <tr>
                  {[
                    'Received',
                    'Receipt',
                    'Feedback',
                    'Original → preferred action',
                    'Preferred score before → after',
                    'Status',
                  ].map((h) => (
                    <th key={h}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {history.data.items.map((f) => (
                  <tr key={f.event_id}>
                    <td>{stamp(f.created_at)}</td>
                    <td>
                      <code title={f.receipt_id}>{f.receipt_id.slice(0, 8)}…</code>
                    </td>
                    <td>{f.feedback_type.replaceAll('_', ' ')}</td>
                    <td>
                      {f.rejected_action ?? '—'} → {f.preferred_action}
                    </td>
                    <td>
                      {f.score_before != null && f.score_after != null
                        ? percent(f.score_before) + ' → ' + percent(f.score_after)
                        : 'Not recorded'}
                    </td>
                    <td>{f.applied ? 'Applied' : 'Recorded'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p>No corrections yet.</p>
        ))}
      {modal && (
        <Modal
          title="Submit correction"
          close={() => {
            if (!lock.current) setModal(false)
          }}
        >
          <form onSubmit={submit}>
            <label>
              Receipt ID
              <input
                value={receipt}
                onChange={(e) => setReceipt(e.target.value)}
                required
                pattern="[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
              />
            </label>
            <label>
              Corrected action
              <select required value={action} onChange={(e) => setAction(e.target.value)}>
                <option value="">Select an action</option>
                {space.config.actions?.map((a) => (
                  <option key={a}>{a}</option>
                ))}
              </select>
            </label>
            {error && <p role="alert">{error}</p>}
            <button disabled={busy} className="action">
              Submit
            </button>
          </form>
        </Modal>
      )}
    </Panel>
  )
}
type Ready = {
  space_name: string
  verified_count: number
  accuracy: number | null
  recommended_minimum: number
  transfer_ready: boolean
  categories: { name: string; gate_status: 'OPEN' | 'CLOSED' }[]
}
type Preview = {
  donor: Ready
  target: {
    space_name: string
    current_verified_count: number
    current_decision_count: number
    current_gate_status: Record<string, string>
  }
  compatible: boolean
  reasons: string[]
  warnings: string[]
  will_transfer: { centroid_count: number }
}
type TransfersPage = {
  transfers: {
    transfer_id: string
    target_space_name: string
    centroid_count: number
    transferred_at: string
  }[]
  items: { id: string; donor_space_id: string; created_at: string; reverted_at?: string }[]
}
export function Transfers({ space, spaces }: { space: Space; spaces: Space[] }) {
  const base = spacePath(space.id) + '/transfer',
    { request } = useApi(),
    reader = useReader()
  const ready = useRead<Ready>(base + '/readiness'),
    history = useRead<TransfersPage>(base + '/history')
  const [modal, setModal] = useState(false),
    [target, choose] = useState(''),
    [overwrite, setOverwrite] = useState(false)
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [message, setMessage] = useState('')
  const path = base + '/preview?target=' + encodeURIComponent(target)
  const preview = useRead<Preview>(modal && target ? path : null),
    lock = useRef(false)
  async function apply() {
    if (lock.current || !preview.data?.compatible || !preview.data.donor.transfer_ready) return
    lock.current = true
    setBusy(true)
    setError('')
    try {
      await request(spacePath(target) + '/transfer/apply', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ donor_space_id: space.id, confirm_overwrite: overwrite }),
      })
      reader.invalidate(spacePath(target) + '/transfer/history')
      reader.invalidate(spacePath(target) + '/gate')
      reader.invalidate(path)
      history.retry()
      ready.retry()
      setModal(false)
      setMessage('Transfer completed.')
    } catch (e) {
      setError(failure(e))
    } finally {
      lock.current = false
      setBusy(false)
    }
  }
  const rows = [
    ...(history.data?.transfers ?? []).map((t) => ({
      id: t.transfer_id,
      at: t.transferred_at,
      name: t.target_space_name,
      detail: fmt(t.centroid_count) + ' centroids sent',
    })),
    ...(history.data?.items ?? []).map((t) => ({
      id: t.id,
      at: t.created_at,
      name: spaces.find((s) => s.id === t.donor_space_id)?.config.name ?? t.donor_space_id,
      detail: t.reverted_at ? 'Reverted' : 'Received',
    })),
  ].sort((a, b) => Date.parse(b.at) - Date.parse(a.at))
  return (
    <>
      <Panel
        title="Transfer readiness"
        tools={
          <button
            className="action"
            disabled={!ready.data?.transfer_ready || spaces.length < 2}
            onClick={() => {
              setModal(true)
              choose('')
              setOverwrite(false)
              setError('')
              setMessage('')
            }}
          >
            New Transfer
          </button>
        }
      >
        {spaces.length < 2 && <p>Create a second space to receive a transfer.</p>}
        {ready.loading && <LoadingSkeleton variant="card" />}
        {ready.error && <Failure retry={ready.retry} />}
        {ready.data && (
          <>
            <h3>{ready.data.transfer_ready ? 'Ready to transfer' : 'Building evidence'}</h3>
            <label className="meter">
              {fmt(ready.data.verified_count)} verified / {fmt(ready.data.recommended_minimum)} required
              <progress value={ready.data.verified_count} max={ready.data.recommended_minimum} />
            </label>
            <div className="tags">
              {ready.data.categories.map((c) => (
                <span key={c.name}>
                  {c.name} <GateStatusBadge status={c.gate_status} />
                </span>
              ))}
            </div>
          </>
        )}
        <p role="status">{message}</p>
      </Panel>
      <Panel title="Transfer history">
        {history.error && <Failure retry={history.retry} />}
        {history.loading ? (
          <LoadingSkeleton variant="table" />
        ) : rows.length ? (
          <div className="scroll-table">
            <table>
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Space</th>
                  <th>Transfer</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((t) => (
                  <tr key={t.id}>
                    <td>{stamp(t.at)}</td>
                    <td>{t.name}</td>
                    <td>{t.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          history.data && <p>No transfers yet.</p>
        )}
      </Panel>
      {modal && (
        <Modal
          title="New transfer"
          close={() => {
            if (!lock.current) setModal(false)
          }}
        >
          <label>
            Target space
            <select
              disabled={busy}
              value={target}
              onChange={(e) => {
                choose(e.target.value)
                setOverwrite(false)
                setError('')
              }}
            >
              <option value="">Select a target</option>
              {spaces
                .filter((s) => s.id !== space.id)
                .map((s) => (
                  <option value={s.id} key={s.id}>
                    {s.config.name}
                  </option>
                ))}
            </select>
          </label>
          {preview.loading && <LoadingSkeleton variant="card" />}
          {preview.error && <Failure retry={preview.retry} />}
          {preview.data && (
            <>
              <h3>Transfer preview</h3>
              <p>
                <strong>Donor · {preview.data.donor.space_name}</strong>
                <br />
                {fmt(preview.data.donor.verified_count)} verified ·{' '}
                {percent(preview.data.donor.accuracy)} accuracy
              </p>
              <p>
                <strong>Target · {preview.data.target.space_name}</strong>
                <br />
                {fmt(preview.data.target.current_verified_count)} verified ·{' '}
                {fmt(preview.data.target.current_decision_count)} decisions
              </p>
              <p>{fmt(preview.data.will_transfer.centroid_count)} centroids to transfer</p>
              {[...preview.data.reasons, ...preview.data.warnings].map((t) => (
                <p key={t}>{t}</p>
              ))}
              <label>
                <input
                  type="checkbox"
                  checked={overwrite}
                  disabled={busy}
                  onChange={(e) => setOverwrite(e.target.checked)}
                />{' '}
                Allow overwriting existing recipient learning
              </label>
              <button
                className="action"
                disabled={busy || !preview.data.compatible || !preview.data.donor.transfer_ready}
                onClick={apply}
              >
                Confirm transfer
              </button>
            </>
          )}
          {error && <p role="alert">{error}</p>}
        </Modal>
      )}
    </>
  )
}
