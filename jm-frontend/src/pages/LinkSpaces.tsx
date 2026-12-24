import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useApi } from '../components/shared/ApiProvider'
import type { Space } from '../workspace'
import { post } from './adminShared'
import { chainRedesignMessage, formatFactorName, spacePath, type Chain } from './data'
import { Modal } from './panels'

export function LinkSpaces({source, spaces, chains, refresh}: {
  source: Space; spaces: Space[]; chains: Chain[]; refresh: () => void
}) {
  const {request} = useApi()
  const [open, setOpen] = useState(false)
  const [targetId, setTargetId] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const linked = chains.some(c => c.source_space_id === source.id || c.target_space_id === source.id)
  const candidates = spaces.filter(s => s.id !== source.id &&
    !chains.some(c => c.source_space_id === source.id && c.target_space_id === s.id))
  const fields = [
    ...(source.config.factors ?? []).map(f => ({value: 'factor:' + f, label: formatFactorName(f)})),
    {value: 'confirmed', label: 'Outcome confirmed'}, {value: 'outcome_quality', label: 'Outcome quality'},
    ...(source.config.actions ?? []).map(a => ({value: 'action:' + a, label: 'Action · ' + a})),
  ]
  const target = candidates.find(s => s.id === targetId)
  function selectRecipient(id: string) {
    const factors = candidates.find(s => s.id === id)?.config.factors ?? []
    const match = source.config.factors?.find(f => factors.includes(f))
    setTargetId(id)
    setFrom(match ? 'factor:' + match : fields[0].value)
    setTo(match ?? factors[0] ?? '')
    setError('')
  }
  async function create() {
    if (busy || !target || !from || !to) return
    setBusy(true)
    setError('')
    try {
      await request(spacePath(source.id) + '/chain', post({target_space_id: target.id, factor_mapping: {[from]: to}}))
      setOpen(false)
      refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to create chain. Please try again.')
    } finally { setBusy(false) }
  }
  return <>
    {!linked && <p>No linked spaces yet. Chain two spaces so verified patterns in one improve scoring in the other.</p>}
    <button className="action" disabled title={chainRedesignMessage}
      onClick={() => {selectRecipient(candidates[0].id); setOpen(true)}}>Link Spaces</button>
    {spaces.length < 2 && <p><Link to="/onboarding">Create a second space to link them</Link></p>}
    {open && <Modal title="Link Spaces" close={() => {if (!busy) setOpen(false)}}>
      <form className="key-form" onSubmit={event => {event.preventDefault(); void create()}}>
        <p>Source: <strong>{source.config.name}</strong> → Recipient: <strong>{target?.config.name}</strong></p>
        <label>Recipient space<select value={targetId} disabled={busy} onChange={event => selectRecipient(event.target.value)}>
          {candidates.map(s => <option key={s.id} value={s.id}>{s.config.name}</option>)}
        </select></label>
        <p>When an outcome is verified, copy the selected source value into the recipient factor.</p>
        <label>Source value<select value={from} disabled={busy} onChange={event => setFrom(event.target.value)}>
          {fields.map(f => <option key={f.value} value={f.value}>{f.label}</option>)}
        </select></label>
        <label>Recipient factor<select value={to} disabled={busy} onChange={event => setTo(event.target.value)}>
          {target?.config.factors?.map(f => <option key={f} value={f}>{formatFactorName(f)}</option>)}
        </select></label>
        <button className="action" disabled title={chainRedesignMessage}>Create Chain</button>
        {error && <p role="alert">{error}</p>}
      </form>
    </Modal>}
  </>
}
