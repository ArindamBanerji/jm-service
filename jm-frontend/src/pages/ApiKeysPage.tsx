import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, useApi } from '../components/shared/ApiProvider'
import { CopyButton, CurrentKey, installCommand, post } from './adminShared'
import { useRead, useTenant } from './data'
import { fingerprint, loadRecords, recordPrefix, saveRecord, type KeyRecord } from './keyRecords'

function KeyCard({ record, secret, current, canRevoke, save, revoke }: {
  record: KeyRecord; secret?: string; current: boolean; canRevoke: boolean
  save: (record: KeyRecord) => void; revoke: () => void
}) {
  const [visible, reveal] = useState(false)
  const [editing, edit] = useState(false)
  const [label, setLabel] = useState(record.label)
  return <article className="adm-card"><header className="adm-heading"><h2>{record.label}</h2>
    <span className="pill neutral">{record.revoked ? 'Revoked' : 'Active'}</span></header>
    <p>{current ? 'Connected key' : 'Issued from this browser'} · Created {record.created
      ? new Date(record.created).toLocaleDateString(undefined, { dateStyle: 'medium' }) : '— date unavailable'}</p>
    <div className="adm-row"><code>{visible && !record.revoked && secret ? secret : '•••••••• ' + record.suffix}</code>
      {secret && !record.revoked && <><button className="adm-button" aria-pressed={visible} onClick={() => reveal(!visible)}>{visible ? 'Hide' : 'Reveal'}</button>
        <CopyButton value={secret} label="Copy key" /></>}</div>
    {editing ? <form onSubmit={e => { e.preventDefault(); if (label.trim()) {save({...record, label: label.trim()}); edit(false)} }}>
      <label>Key label<input required maxLength={80} value={label} onChange={e => setLabel(e.target.value)} /></label>
      <button className="adm-button" disabled={!label.trim()}>Save label</button>
      <button type="button" className="quiet" onClick={() => edit(false)}>Cancel</button></form> :
      <div className="adm-row"><button className="quiet" onClick={() => {setLabel(record.label); edit(true)}}>Edit label</button>
        {canRevoke && !record.revoked && record.id && <button className="quiet" onClick={revoke}>Revoke</button>}</div>}
  </article>
}

function KeyManager({ tenant, currentId, owner }: {tenant: string; currentId?: string; owner: boolean}) {
  const { apiKey, request, setApiKey } = useApi()
  const [records, setRecords] = useState(() => loadRecords(tenant))
  const [current, setCurrent] = useState('')
  const [name, setName] = useState('')
  const [secrets, setSecrets] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [target, setTarget] = useState<KeyRecord | null>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    let active = true
    fingerprint(apiKey).then(id => { if (active) setCurrent(id) })
    const sync = (e: StorageEvent) => {
      if (!e.key || e.key.startsWith(recordPrefix(tenant))) setRecords(loadRecords(tenant))
    }
    window.addEventListener('storage', sync)
    return () => { active = false; window.removeEventListener('storage', sync) }
  }, [apiKey, tenant])
  useEffect(() => { if (target) dialog.current?.showModal(); else dialog.current?.close() }, [target])
  function save(record: KeyRecord) {
    const persisted = saveRecord(tenant, record)
    setRecords(old => [...old.filter(item => item.fingerprint !== record.fingerprint), record])
    if (!persisted) setNotice('Browser storage is unavailable. These details are available for this visit.')
  }
  const connected: KeyRecord = {label: 'Workspace key', suffix: apiKey.slice(-4), fingerprint: current,
    ...records.find(item => item.fingerprint === current), ...(currentId && {id: currentId})}
  const path = 'tenants/' + encodeURIComponent(tenant) + '/keys'
  async function create() {
    if (busy || !name.trim()) return
    setBusy(true); setNotice('')
    try {
      const key = await request<{key_id: string; api_key: string}>(path, post({role: 'scorer'}))
      const tag = await fingerprint(key.api_key)
      setSecrets(prev => ({...prev, [tag]: key.api_key}))
      setNotice('Key created. Copy it before leaving this page.')
      save({fingerprint: tag, issuedHere: true, id: key.key_id, label: name.trim(), suffix: key.api_key.slice(-4), created: new Date().toISOString()})
      setName('')
    } catch (e) { setNotice(e instanceof ApiError && e.status === 403 ? 'Creating keys requires an owner key.' : 'Creation could not be confirmed. Check your workspace before retrying.') }
    finally { setBusy(false) }
  }
  async function revoke() {
    if (busy || !target?.id) return
    setBusy(true); setNotice('')
    try {
      await request(path + '/' + encodeURIComponent(target.id), {method: 'DELETE'})
      save({...target, revoked: true})
      setSecrets(old => { const next = {...old}; delete next[target.fingerprint]; return next })
      setNotice('Key revoked.')
      if (target.fingerprint === current) setApiKey('')
    } catch { setNotice('Could not confirm revocation. Check your connection and key permissions.') }
    finally { setBusy(false); setTarget(null) }
  }
  const list = [connected, ...records.filter(item => owner && item.issuedHere && item.fingerprint !== current)]
  return <>
    <p>Labels and issuance history are saved in this browser. Status for other keys reflects the last action recorded here.</p>
    {current && list.map(record => <KeyCard key={record.fingerprint} record={record} current={record === connected}
      secret={record === connected ? apiKey : secrets[record.fingerprint]} canRevoke={owner}
      save={save} revoke={() => setTarget(record)} />)}
    {owner && <form className="adm-card" onSubmit={e => { e.preventDefault(); void create() }}>
      <h2>Create a scoring key</h2><p>Give your evaluation script its own key to score decisions in this workspace.</p>
      <label>Key name<input required maxLength={80} value={name} onChange={e => setName(e.target.value)} /></label>
      <button className="action" disabled={busy || !name.trim()}>Create new key</button>
    </form>}
    {notice && <p role="status">{notice}</p>}
    <dialog className="adm-dialog" ref={dialog} aria-labelledby="revoke-title" onCancel={e => { if (busy) e.preventDefault(); else setTarget(null) }}>
      <h2 id="revoke-title">Revoke {target?.label}?</h2><p>Requests using this key will stop working immediately.
        {target?.fingerprint === current && ' This will also disconnect this browser. Save another owner key or use account recovery to reconnect.'}</p>
      <button className="adm-button" disabled={busy} onClick={() => setTarget(null)}>Cancel</button>
      <button className="action" disabled={busy} onClick={() => void revoke()}>Confirm revocation</button>
    </dialog>
  </>
}

export function ApiKeysPage() {
  const { usage, usageError, retry } = useTenant()
  const details = useRead<{key_id?: string; key_role?: string}>('usage?details=true')
  return <div className="adm-page"><header><h1>API Keys</h1></header>
    {usage && <KeyManager key={usage.tenant_id} tenant={usage.tenant_id} currentId={details.data?.key_id} owner={details.data?.key_role === 'owner'} />}
    {!usage && <section className="adm-card"><h2>Connected key</h2><CurrentKey /></section>}
    {details.error && <p role="alert">Key permissions unavailable. <button onClick={details.retry}>Retry</button></p>}
    <section className="adm-card"><h2>Workspace usage</h2>
      {usage && <><p className="plan">{usage.plan}</p><p><strong>{usage.scored.toLocaleString()} / {usage.quota?.toLocaleString() ?? 'Unlimited'}</strong> decisions this month</p></>}
      {usageError && <p role="alert">Usage unavailable. <button onClick={retry}>Retry</button></p>}
      {!usage && !usageError && <p>Loading usage…</p>}
      <Link to="/billing">Upgrade</Link>
    </section>
    <section className="adm-card"><h2>Connect the Python SDK</h2><p>Set JM_API_KEY in your environment, install the SDK, then list your decision spaces.</p>
      <pre>{installCommand}</pre><pre>{'from graph_attention_engine.hosted import JMClient; print(JMClient(base_url="https://dlj.dakshineshwari.net/jm").list_spaces().items)'}</pre>
    </section>
  </div>
}
