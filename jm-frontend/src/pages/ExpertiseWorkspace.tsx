import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ApiError, useApi } from '../components/shared/ApiProvider'
import { LoadingSkeleton } from '../components/shared/LoadingSkeleton'
import { useRead } from './data'
import { Panel } from './panels'

type Demand = { kind: string; entity_id?: string; category?: string; qualifying_count?: number }
type Page<T> = { items: T[]; next_cursor: string | null }
type Hint = {
  receipt_id: string
  entity_id: string
  category: string
  source_kind: string
  source_ref: string
  source_version: number
  locator: number
  extraction_confidence: number
  scorer_revision: number
  ranked: { action: string; distance: number }[]
  recommended_action: string
  reviewed_action: string | null
  evidence_policy: string
  evidence_source: string | null
  review_state: string
  eligibility: string
  verified_primary: number
  graduation_threshold: number
  advisory_weight: number
  proximity_score: number
}
type Preview = {
  scan_id: string
  reason_counts: Record<string, number>
  ingested: number
  items: {
    candidate_id: string
    reason: string
    category: string
    confidence: number
    locator: number
  }[]
}
const names: Record<string, string> = {
  meeting: 'Meeting transcript',
  case_note: 'Case note',
  email: 'Email',
}
const sourceName = (kind: string) => names[kind] ?? kind
function message(e: unknown) {
  if (e instanceof ApiError) return e.message
  return 'Data temporarily unavailable. Please try again.'
}

function OutcomeForm({
  hint,
  actions,
  save,
  defer,
  busy,
}: {
  hint: Hint
  actions: string[]
  save: (data: Record<string, unknown>) => void
  defer: () => void
  busy: boolean
}) {
  const [action, setAction] = useState(''),
    [evidence, setEvidence] = useState(''),
    [at, setAt] = useState(''),
    [signed, setSigned] = useState(''),
    [error, setError] = useState('')
  const first = useRef<HTMLSelectElement>(null)
  useEffect(() => {
    first.current?.focus()
  }, [])
  function submit(e: FormEvent) {
    e.preventDefault()
    try {
      const stamp = new Date(at)
      if (Number.isNaN(stamp.getTime()) || !/(?:Z|[+-]\d{2}:\d{2})$/i.test(at.trim())) throw Error()
      const envelope = signed.trim() ? JSON.parse(signed) : undefined
      save({
        receipt_id: hint.receipt_id,
        executed_action: action,
        evidence_id: evidence.trim(),
        observed_at: at.trim(),
        ...(envelope ? { signed_evidence: envelope } : {}),
      })
    } catch {
      setError('Check the observation time and signed evidence JSON.')
    }
  }
  return (
    <form className="hint-form" onSubmit={submit}>
      <label>
        Observed action
        <select ref={first} required value={action} onChange={(e) => setAction(e.target.value)}>
          <option value="">Select the action actually executed</option>
          {actions.map((a) => (
            <option key={a}>{a}</option>
          ))}
        </select>
      </label>
      <label>
        Outcome evidence ID
        <input required value={evidence} onChange={(e) => setEvidence(e.target.value)} />
      </label>
      <label>
        Observation time (with UTC offset)
        <input
          required
          placeholder="YYYY-MM-DDTHH:mm:ssZ"
          value={at}
          onChange={(e) => setAt(e.target.value)}
        />
      </label>
      <label>
        Signed evidence {hint.evidence_policy === 'attested_only' ? '(required)' : '(optional)'}
        <textarea
          required={hint.evidence_policy === 'attested_only'}
          value={signed}
          onChange={(e) => setSigned(e.target.value)}
        />
      </label>
      {error && <p role="alert">{error}</p>}
      <footer>
        <button type="submit" className="action" disabled={busy}>
          Record observed outcome
        </button>
        <button type="button" className="quiet" onClick={defer} disabled={busy}>
          Defer review
        </button>
      </footer>
    </form>
  )
}

function ScanPreview({ base, refresh }: { base: string; refresh: () => void }) {
  const { request } = useApi()
  const [scanId, setScanId] = useState(''),
    [preview, setPreview] = useState<Preview>(),
    [busy, setBusy] = useState(false)
  const [error, setError] = useState(''),
    [stale, setStale] = useState(false)
  const [source, setSource] = useState(''),
    [scanForm, setScanForm] = useState(false)
  const policy = useRead<{ enabled: boolean }>(base + '/expertise/policy')
  const keys = useRef(new Map<string, string>())
  const scanKey = useRef('')
  async function scan(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const envelope: unknown = JSON.parse(source)
      if (!scanKey.current) scanKey.current = crypto.randomUUID()
      const report = await request<Preview>(base + '/expertise/scan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': scanKey.current },
        body: JSON.stringify(envelope),
      })
      setPreview(report)
      setScanId(report.scan_id)
      setStale(false)
      setScanForm(false)
      setSource('')
      scanKey.current = ''
    } catch (e) {
      setError(e instanceof SyntaxError ? 'Enter a valid JSON source envelope.' : message(e))
    } finally {
      setBusy(false)
    }
  }
  async function open(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    setStale(false)
    setPreview(undefined)
    try {
      setPreview(
        await request<Preview>(
          base + '/expertise/scans/' + encodeURIComponent(scanId.trim()) + '?limit=100'
        )
      )
    } catch (e) {
      setError(message(e))
      setStale(e instanceof ApiError && [409, 410].includes(e.status))
    } finally {
      setBusy(false)
    }
  }
  async function issue(candidate: string) {
    if (!preview || busy) return
    setBusy(true)
    setError('')
    const key = keys.current.get(candidate) ?? crypto.randomUUID()
    keys.current.set(candidate, key)
    try {
      await request(base + '/expertise/ingest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key },
        body: JSON.stringify({ scan_id: preview.scan_id, candidate_id: candidate }),
      })
      setPreview(undefined)
      refresh()
    } catch (e) {
      setError(message(e))
      setStale(e instanceof ApiError && [409, 410].includes(e.status))
    } finally {
      setBusy(false)
    }
  }
  if (!policy.data?.enabled) return null
  return (
    <details>
      <summary>Open owner scan preview</summary>
      <form className="hint-form" onSubmit={open}>
        <label>
          Scan ID
          <input required value={scanId} onChange={(e) => setScanId(e.target.value)} />
        </label>
        <button className="quiet" disabled={busy}>
          Open preview
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      {stale && <p>Rescan the source and open its new scan ID.</p>}
      <button className="quiet" disabled={busy} onClick={() => setScanForm(!scanForm)}>
        {stale ? 'Rescan source' : 'New dry-run scan'}
      </button>
      {scanForm && (
        <form className="hint-form" onSubmit={scan}>
          <label>
            Approved source envelope (JSON)
            <textarea
              required
              rows={6}
              value={source}
              onChange={(e) => {
                setSource(e.target.value)
                scanKey.current = ''
              }}
            />
          </label>
          <button className="action" disabled={busy}>
            Run dry scan
          </button>
        </form>
      )}
      {preview && (
        <div>
          <h4>Dry-run results</h4>
          <p>
            {Object.entries(preview.reason_counts)
              .map(([reason, n]) => `${reason.replaceAll('_', ' ')} · ${n}`)
              .join(' / ')}{' '}
            · {preview.ingested} ingested
          </p>
          {preview.items
            .filter((i) => i.reason === 'eligible')
            .map((i) => (
              <button
                key={i.candidate_id}
                className="quiet"
                disabled={busy || stale}
                onClick={() => void issue(i.candidate_id)}
              >
                Issue hint for segment {i.locator + 1}
              </button>
            ))}
        </div>
      )}
    </details>
  )
}

function HintList({
  base,
  actions,
  mode,
  revision,
  refresh,
  watch,
}: {
  base: string
  actions: string[]
  mode: 'pending' | 'reviewed'
  revision: number
  refresh: () => void
  watch: (id: string) => void
}) {
  const { request } = useApi()
  const [rows, setRows] = useState<Hint[]>([]),
    [error, setError] = useState(''),
    [status, setStatus] = useState(''),
    [selected, select] = useState(''),
    [busy, setBusy] = useState(false),
    [loading, setLoading] = useState(true),
    [cursor, setCursor] = useState<string | null>(null),
    [next, setNext] = useState<string | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      const qs = new URLSearchParams({ state: mode, limit: '20' })
      if (cursor) qs.set('cursor', cursor)
      const page = await request<Page<Hint>>(base + '/expertise/hints?' + qs, {
        signal: controller.signal,
      })
      const items = page.items
      if (mode === 'reviewed')
        items.sort(
          (a, b) =>
            a.entity_id.localeCompare(b.entity_id) ||
            a.category.localeCompare(b.category) ||
            b.proximity_score * b.advisory_weight - a.proximity_score * a.advisory_weight ||
            a.receipt_id.localeCompare(b.receipt_id)
        )
      if (!controller.signal.aborted) {
        setNext(page.next_cursor)
        setRows(items)
        setError('')
        setLoading(false)
      }
    }
    load().catch((e) => {
      if (!controller.signal.aborted) {
        setError(message(e))
        setRows([])
        setLoading(false)
      }
    })
    return () => controller.abort()
  }, [base, mode, revision, request, cursor])
  async function save(data: Record<string, unknown>) {
    setBusy(true)
    setStatus('')
    setError('')
    try {
      const result = await request<{ verdict: string }>(base + '/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      })
      select('')
      setStatus(
        result.verdict === 'NO_LABEL'
          ? 'Outcome pending. The hint still needs review.'
          : 'Outcome recorded. Primary scoring is unchanged.'
      )
      refresh()
    } catch (e) {
      setError(message(e))
      if (e instanceof ApiError && [404, 409, 410].includes(e.status)) {
        select('')
        refresh()
      }
    } finally {
      setBusy(false)
    }
  }
  return (
    <section aria-label={mode === 'pending' ? 'Hint review queue' : 'Reviewed advisory hints'}>
      <h3>{mode === 'pending' ? 'Hint review queue' : 'Reviewed advisory hints'}</h3>
      {loading && <LoadingSkeleton variant="card" />}
      {error && <p role="alert">{error}</p>}
      {status && <p role="status">{status}</p>}
      {!loading && !error && !rows.length && (
        <p>{mode === 'pending' ? 'No pending hints.' : 'No active reviewed advice.'}</p>
      )}
      {rows.map((h) => (
        <article className="expert-receipt hint-receipt" key={h.receipt_id}>
          <header>
            <strong>Advisory — from {sourceName(h.source_kind)}</strong>
            <span>{h.review_state}</span>
          </header>
          <h4>{h.reviewed_action ?? h.recommended_action}</h4>
          {h.review_state === 'rejected' && (
            <p>
              Original hint {h.recommended_action} · Observed action {h.reviewed_action}
            </p>
          )}
          <p>
            {h.category} · {h.eligibility.replaceAll('_', ' ')} · {h.verified_primary}/
            {h.graduation_threshold} verified primary outcomes
          </p>
          <p>
            Extraction confidence {h.extraction_confidence.toFixed(2)} · Scorer revision{' '}
            {h.scorer_revision}
          </p>
          <p>
            Action distances · {h.ranked.map((r) => r.action + ' ' + r.distance.toFixed(3)).join(' / ')}
          </p>
          {mode === 'pending' && <p>Advisory weight {h.advisory_weight.toFixed(2)}</p>}
          <p>
            Source version {h.source_version} · Segment {h.locator + 1}
          </p>
          <details>
            <summary>Source reference</summary>
            <p>
              Source <code>{h.source_ref}</code>
            </p>
            <p>
              Subject <code>{h.entity_id}</code>
            </p>
            <p>
              Receipt <code>{h.receipt_id}</code>
            </p>
          </details>
          {mode === 'reviewed' ? (
            <p>
              Advisory weight {h.advisory_weight.toFixed(2)} · {h.evidence_source} outcome
            </p>
          ) : selected === h.receipt_id ? (
            <OutcomeForm
              hint={h}
              actions={actions}
              busy={busy}
              save={(data) => void save(data)}
              defer={() => {
                select('')
                setStatus('Review deferred. The hint remains pending.')
              }}
            />
          ) : (
            <button
              className="quiet"
              onClick={() => {
                select(h.receipt_id)
                watch(h.entity_id)
                setStatus('')
              }}
            >
              Review observed outcome
            </button>
          )}
        </article>
      ))}
      {(next || cursor) && (
        <footer className="pager">
          {cursor && (
            <button
              className="quiet"
              disabled={busy}
              onClick={() => {
                select('')
                setCursor(null)
              }}
            >
              First page
            </button>
          )}
          {next && (
            <button
              className="quiet"
              disabled={busy}
              onClick={() => {
                select('')
                setCursor(next)
              }}
            >
              Next page
            </button>
          )}
        </footer>
      )}
    </section>
  )
}

export function ExpertiseWorkspace({
  base,
  actions,
  revision,
}: {
  base: string
  actions: string[]
  revision: number
}) {
  const demand = useRead<Page<Demand>>(base + '/expertise/demand')
  const [tick, update] = useState(0),
    [subject, watch] = useState(''),
    [subjectInput, setSubjectInput] = useState(''),
    [eligibility, setEligibility] = useState('')
  const { request } = useApi()
  const refresh = () => {
    update((n) => n + 1)
    demand.retry()
  }
  useEffect(() => {
    if (!demand.data?.items) return
    const timer = window.setInterval(() => {
      update((n) => n + 1)
      demand.retry()
    }, 30000)
    return () => clearInterval(timer)
  }, [demand.data, demand.retry])
  useEffect(() => {
    setEligibility('')
    if (!subject) return
    const controller = new AbortController()
    request<{ graduated: boolean; state: string; qualifying_count: number }>(base + '/expertise/eligibility/' + encodeURIComponent(subject), {
      signal: controller.signal,
    })
      .then((r) => {
        if (!controller.signal.aborted) setEligibility(r.graduated ? 'Established — advisory no longer active'
          : r.state === 'history_unknown' ? 'History unknown — advice withheld.' : 'Cold subject · '+r.qualifying_count+' verified primary outcomes')
      })
      .catch(e => { if (!controller.signal.aborted) setEligibility(message(e)) })
    return () => controller.abort()
  }, [base, subject, revision, tick, request])
  if (demand.error instanceof ApiError && [403, 404].includes(demand.error.status)) return null
  if (demand.loading) return <LoadingSkeleton variant="card" />
  if (demand.error)
    return (
      <Panel title="Expertise review">
        <p>Demand unavailable.</p>
        <button className="quiet retry-button" onClick={demand.retry}>
          Retry demand
        </button>
      </Panel>
    )
  if (!Array.isArray(demand.data?.items)) return null
  const items = demand.data.items
  return (
    <Panel title="Expertise review">
      <div className="hint-workspace">
        <div>
          <h3>Demand summary</h3>
          <button className="quiet" onClick={refresh}>
            Refresh expertise
          </button>
          <p>
            {['cold_entities', 'sparse_categories', 'inactive_agents', 'boundary_zones']
              .map(
                (kind) => `${items.filter((i) => i.kind === kind).length} ${kind.replaceAll('_', ' ')}`
              )
              .join(' · ')}
            {demand.data?.next_cursor ? ' (first page)' : ''}
          </p>
        </div>
        <details><summary>Check subject eligibility</summary>
          <form className="hint-form" onSubmit={e=>{e.preventDefault();watch(subjectInput.trim());update(n=>n+1)}}>
            <label>Subject ID<input required value={subjectInput} onChange={e=>setSubjectInput(e.target.value)} /></label>
            <button className="quiet">Check eligibility</button>
          </form></details>
        {eligibility && <p role="status">{eligibility}</p>}
        <HintList
          base={base}
          actions={actions}
          mode="pending"
          revision={revision + tick}
          refresh={refresh}
          watch={watch}
        />
        <HintList
          base={base}
          actions={actions}
          mode="reviewed"
          revision={revision + tick}
          refresh={refresh}
          watch={watch}
        />
        <ScanPreview base={base} refresh={refresh} />
      </div>
    </Panel>
  )
}
