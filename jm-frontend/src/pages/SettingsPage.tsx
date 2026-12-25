import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, useApi, writePreference } from '../components/shared/ApiProvider'
import { GateStatusBadge } from '../components/shared/GateStatusBadge'
import { CopyButton, CurrentKey, IntegrationGuides, post, useAdminSpaces } from './adminShared'

import { Failure } from './panels'
import { ErrorBoundary } from '../components/shared/ErrorBoundary'
import { LoadingSkeleton } from '../components/shared/LoadingSkeleton'
import { normalizeUsage } from '../workspace'

type Usage = { tenant_id?: string; plan: string; key_role?: string; scored: number; quota: number | null; space_limit?: number; daily?: {day:string; count:number}[] }
type Overview = { total_decisions:number; gate_status:'OPEN'|'CLOSED' }
type Hook = {id:string; url:string; events:string[]; active:boolean; signing_secret?:string}
const unavailable = 'Request temporarily unavailable. Please try again.'

function Webhooks({ owner, enabled }: { owner:boolean; enabled:boolean }) {
  const { spaces } = useAdminSpaces()
  const { request } = useApi()
  const [chosen, select] = useState('')
  const id = spaces.some(s=>s.id === chosen) ? chosen : spaces[0]?.id
  const [scope, setScope] = useState<'global'|'space'|'absent'|null>(null)
  const path = scope === 'global' ? 'webhooks' : 'spaces/' + id + '/webhooks'
  const [hooks, setHooks] = useState<Hook[]>([])
  const [url,setUrl] = useState('')
  const [events,setEvents] = useState(['CONFIRM'])
  const [notice,setNotice] = useState('')
  const [secret,setSecret] = useState('')
  const [busy,setBusy] = useState(false)
  const [loaded,setLoaded] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!enabled) return
    const ac = new AbortController()
    setScope(null); setNotice(''); setLoaded(''); setSecret(''); setHooks([])
    async function list(endpoint:string) {
      const all:Hook[] = []
      let cursor:string|null = null
      do {
        const page: {items:Hook[]; next_cursor?:string|null} = await request(endpoint + (cursor ? '?cursor=' + encodeURIComponent(cursor) : ''), {signal:ac.signal})
        all.push(...page.items.filter(h=>h.active !== false)); cursor = page.next_cursor || null
      } while (cursor)
      return all
    }
    async function load() {
      let mode:'global'|'space' = 'global'
      let all:Hook[]
      try { all = await list('webhooks') } catch(e) {
        if (!(e instanceof ApiError && e.status === 404)) throw e
        mode = 'space'
        if (!id) {
          if (!ac.signal.aborted) setScope('absent')
          return
        }
        all = await list('spaces/' + id + '/webhooks')
      }
      if (!ac.signal.aborted) { setScope(mode); setHooks(all); setLoaded(id) }
    }
    load().catch(e=>{ if (!ac.signal.aborted) {
      if (e instanceof ApiError && e.status === 404) setScope('absent')
      else setNotice(e instanceof ApiError && e.status === 403 ? 'Webhook configuration requires an eligible plan and owner key.' : unavailable)
    } })
    return ()=>ac.abort()
  }, [id,request,enabled,attempt])
  if (!enabled) return <section className="adm-card" aria-label="Webhook configuration"><h2>Webhook configuration</h2><p>Webhooks available on Pro and above</p></section>
  if (scope === 'absent') return null
  async function change(action:()=>Promise<void>) {
    setBusy(true); setNotice('')
    try { await action() } catch { setNotice(unavailable) } finally { setBusy(false) }
  }
  function add(e:FormEvent) {
    e.preventDefault()
    void change(async()=>{
      const item = await request<Hook>(path,post({url,events}))
      setSecret(item.signing_secret || ''); setHooks(h=>[...h,item]); setUrl('')
    })
  }
  return <section className="adm-card"><h2>Webhook configuration</h2>
    {scope !== 'global' && <label>Space<select value={id || ''} disabled={busy} onChange={e=>select(e.target.value)}>
      {spaces.map(s=><option key={s.id} value={s.id}>{s.config.name}</option>)}</select></label>}
    {loaded === id && scope && <>{hooks.length ? <ul className="adm-list">{hooks.map(h=><li key={h.id}>
      <div><strong>{h.url}</strong><small>{h.events.join(' · ')}</small></div>
      {owner && <div className="adm-row"><button className="adm-button" disabled={busy} onClick={()=>change(async()=>{
        const r = await request<{status_code:number}>(path+'/'+h.id+'/test',{method:'POST'})
        setNotice('Test delivery returned HTTP ' + r.status_code)
      })}>Test webhook</button><button className="adm-button" disabled={busy} onClick={()=>change(async()=>{
        await request(path+'/'+h.id,{method:'DELETE'}); setHooks(list=>list.filter(item=>item.id!==h.id))
      })}>Delete webhook</button></div>}</li>)}</ul> : <p>No active webhooks</p>}
      {owner && <form onSubmit={add}><label>Webhook URL<input required type="url" placeholder="https://" value={url} onChange={e=>setUrl(e.target.value)} /></label>
        <fieldset><legend>Event types</legend>{['CONFIRM','OVERRIDE'].map(v=><label className="adm-choice" key={v}>
          <input type="checkbox" checked={events.includes(v)} onChange={e=>setEvents(e.target.checked ? [...events,v] : events.filter(x=>x!==v))}/>{v}</label>)}</fieldset>
        <button className="adm-button" disabled={busy || !events.length}>Add webhook</button></form>}
      {secret && <div className="adm-row">Save the signing secret now. <CopyButton value={secret} label="Copy signing secret" /></div>}
    </>}
    {!scope && !notice && <LoadingSkeleton variant="text"/>}
    {notice && !scope ? <Failure retry={() => setAttempt(n => n + 1)} text={notice}/> : notice && <p role="status">{notice}</p>}
  </section>
}

export function SettingsPage() {
  const { spaces,setSpaces,refresh } = useAdminSpaces()
  const { request,setApiKey } = useApi()
  const [usage,setUsage] = useState<Usage|null>(null)
  const [details,setDetails] = useState<Record<string,Overview>>({})
  const [retention,setRetention] = useState<{retention_days:number|null;oldest_decision_date:string|null;decisions_at_risk:number;old_key_expires_at:string|null}|null>(null)
  const [replacement,setReplacement] = useState('')
  const [now,setNow] = useState(Date.now)
  const [error,setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [usageError,setUsageError] = useState(false)
  const [confirm,setConfirm] = useState<{id:string;name:string}|null>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const [busy,setBusy] = useState(false)
  useEffect(()=>{
    const ac = new AbortController()
    setUsageError(false)
    request<Usage>('usage?details=true',{signal:ac.signal}).then(value => { if (!ac.signal.aborted) setUsage(normalizeUsage(value)) }).catch(()=>{if(!ac.signal.aborted)setUsageError(true)})
    request<NonNullable<typeof retention>>('account/retention',{signal:ac.signal})
      .then(value=>{if(!ac.signal.aborted)setRetention(value)}).catch(()=>{})
    return ()=>ac.abort()
  },[request,attempt])
  useEffect(()=>{
    const ac = new AbortController()
    async function load() {
      for(let i=0;i<spaces.length;i+=4) await Promise.all(spaces.slice(i,i+4).map(async s=>{
        try { const d=await request<Overview>('spaces/'+s.id+'/dashboard/overview',{signal:ac.signal})
          if(!ac.signal.aborted)setDetails(prev=>({...prev,[s.id]:d}))
        } catch { /* A limited role can still view the space name and dates. */ }
      }))
    }
    void load(); return ()=>ac.abort()
  },[request,spaces])
  useEffect(()=>{if(confirm)dialog.current?.showModal();else dialog.current?.close()},[confirm])
  const owner = usage?.key_role === 'owner'
  const expiry = Date.parse(retention?.old_key_expires_at || '')
  useEffect(()=>{
    if (!Number.isFinite(expiry)) return
    const interval = window.setInterval(()=>setNow(Date.now()), 30_000)
    return ()=>window.clearInterval(interval)
  },[expiry])
  function dismissReplacement() {
    setApiKey(replacement)
    setReplacement('')
    setConfirm(null)
  }
  async function perform() {
    if (!confirm || busy) return
    setBusy(true);setError('')
    try {
      if(confirm.id === 'rotate') {
        const r = await request<{api_key:string;old_key_expires_at:string}>('account/rotate-key',{method:'POST'})
        if (!r.api_key) throw new Error('The service did not return a replacement key.')
        writePreference('jm.brain.apiKey', r.api_key)
        setReplacement(r.api_key)
        setRetention(prev=>prev && {...prev,old_key_expires_at:r.old_key_expires_at})
        return
      } else {
        await request('spaces/'+confirm.id,{method:'DELETE'})
        setSpaces(prev=>prev?.filter(s=>s.id!==confirm.id) ?? null);refresh()
      }
      setConfirm(null)
    } catch { setError(unavailable) }
    finally {setBusy(false)}
  }
  const daily=usage?.daily, peak=Math.max(0,...(daily || []).map(d=>d.count))
  return <div className="adm-page"><header><h1>Settings</h1></header>
    <div className="adm-split"><ErrorBoundary>{() => <section className="adm-card"><h2>API keys</h2>
      {usage?.tenant_id && <p>Tenant ID · <code style={{overflowWrap:"anywhere"}}>{usage.tenant_id}</code></p>}
      <p>Current key {usage?.key_role && <span className="pill neutral">{usage.key_role}</span>}</p><CurrentKey />
      {owner && <button className="adm-button" onClick={()=>{setError('');setConfirm({id:'rotate',name:'Rotate API Key?'})}}>Rotate API Key</button>}
      {expiry > now && <p>Previous key expires in {Math.ceil((expiry-now)/60000)} minutes.</p>}
      {owner && <><h3>Decision retention</h3>{retention ? <p>{retention.retention_days === null ? 'Unlimited' : retention.retention_days+' days'} · {retention.decisions_at_risk} decisions at risk
        {retention.oldest_decision_date && ' · Oldest '+retention.oldest_decision_date}</p> : <p>Retention details unavailable</p>}</>}
    </section>}</ErrorBoundary><ErrorBoundary>{() => <section className="adm-card"><div className="adm-heading"><h2>Usage &amp; billing</h2>{usage?.plan && <span className="pill neutral adm-plan">{usage.plan}</span>}</div>
      {usage ? <><p>Decisions this month <strong>{usage.scored.toLocaleString()} / {usage.quota?.toLocaleString() ?? 'unlimited'}</strong></p>
        {usage.quota != null && <progress aria-label="Decisions this month" value={usage.scored} max={usage.quota}/>}
        {daily?.length ? <figure><figcaption>Daily decisions · last 30 days (UTC)</figcaption>
          <svg role="img" aria-label={'Daily decisions, peak '+peak} viewBox="0 0 300 62" preserveAspectRatio="none"><line x1="0" x2="300" y1="60" y2="60" stroke="var(--border)"/>{daily.map((d,i)=><rect key={d.day} x={i*10+1} width="7" y={60-56*d.count/Math.max(1,peak)} height={56*d.count/Math.max(1,peak)} fill="currentColor"><title>{d.day+' · '+d.count}</title></rect>)}</svg>
          <div className="adm-axis"><small>{daily[0].day}</small><small>{daily[daily.length-1].day}</small></div></figure> : <p>Daily usage unavailable</p>}</> : usageError ? <Failure text="Usage temporarily unavailable" retry={() => setAttempt(n => n+1)}/> : <LoadingSkeleton variant="card"/>}
      <a href="#pricing">Upgrade</a>
      {' · '}<Link to="/billing">Billing history</Link>
      {owner && usage?.tenant_id && usage.plan !== 'free' && <button className="quiet" onClick={async () => {
        try {
          const result = await request<{portal_url?: string; url?: string}>('tenants/' + usage.tenant_id + '/portal', {method: 'POST'})
          const url = result.portal_url || result.url
          if (url && new URL(url).protocol === 'https:') window.location.assign(url)
          else setError('Billing portal unavailable')
        } catch { setError(unavailable) }
      }}>Manage or downgrade subscription</button>}
    </section>}</ErrorBoundary></div>
    <ErrorBoundary>{() => <section className="adm-card"><div className="adm-heading"><h2>Spaces</h2><small>{spaces.length} / {usage?.space_limit ?? '—'} spaces {usage?.space_limit != null && spaces.length > usage.space_limit && (
      <span className="pill warning" tabIndex={0} title="Contact support to increase your space limit.">(over limit)</span>
    )}</small></div>
      <ul className="adm-list">{spaces.map(s=><li key={s.id}><div><Link to={'/spaces/'+s.id}>{s.config.name}</Link>
        <small>{details[s.id]?.total_decisions?.toLocaleString() ?? '—'} decisions{(s.config.effective_from || s.config.effective_until) && ' · '+(s.config.effective_from || 'Open start')+' → '+(s.config.effective_until || 'Open end')}</small></div>
        <div className="adm-row">{details[s.id]?.gate_status && <GateStatusBadge status={details[s.id].gate_status}/>}
        {owner && <button className="adm-button" onClick={()=>{setError('');setConfirm({id:s.id,name:'Delete '+s.config.name+'?'})}}>Delete space</button>}</div></li>)}</ul>
    </section>}</ErrorBoundary>
    {error && !confirm && <p role="alert">{error}</p>}
    {usage?.plan && <ErrorBoundary><Webhooks owner={owner} enabled={['pro', 'business', 'enterprise'].includes(usage.plan)}/></ErrorBoundary>}<ErrorBoundary><IntegrationGuides/></ErrorBoundary>
    <dialog className="adm-dialog" ref={dialog} aria-labelledby="adm-confirm" onCancel={e=>{if(busy)e.preventDefault();else if(replacement)dismissReplacement();else setConfirm(null)}}>
      <h2 id="adm-confirm">{replacement?'Your new API key':confirm?.name}</h2>
      {replacement ? <><code style={{overflowWrap:'anywhere'}}>{replacement}</code><div className="adm-row"><CopyButton value={replacement} label="Copy new key"/><button onClick={dismissReplacement}>Done</button></div></> : <>
      <p>{confirm?.id==='rotate'?'Your current key will stop working in 24 hours.':'This removes the space from the workspace.'}</p>
      <div className="adm-row"><button className="adm-button" autoFocus disabled={busy} onClick={()=>setConfirm(null)}>Cancel</button><button className="action" disabled={busy} onClick={perform}>Confirm</button></div>
      {error && <p role="alert">{error}</p>}</>}
    </dialog>
  </div>
}
