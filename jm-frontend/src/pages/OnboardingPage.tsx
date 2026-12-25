import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useApi } from '../components/shared/ApiProvider'
import { TierBadge } from '../components/shared/TierBadge'
import { EntityMemoryProvenance } from '../components/shared/EntityMemoryProvenance'
import { CopyButton, CurrentKey, installCommand, post, useAdminSpaces } from './adminShared'
import { detailPath, formatFactorName } from './data'
import type { Space } from '../workspace'

type Axes = { categories:string[]; actions:string[]; factors:string[] }
export const templateFactorLabels: Record<string, string[]> = {
  'Insurance Claims': ['Documentation completeness', 'Prior claim history', 'Policy coverage match', 'Fraud risk indicators', 'Claim amount vs threshold', 'Adjuster confidence'],
  'Invoice Matching': ['PO line match', 'Amount variance', 'Supplier history', 'Approval chain status', 'Duplicate risk', 'Payment terms compliance'],
  'Security Triage': ['Threat severity', 'Asset criticality', 'Attack vector novelty', 'Blast radius', 'Response urgency', 'False positive likelihood'],
  'Field Service': ['Equipment criticality', 'Failure probability', 'Parts availability', 'Technician skill match', 'Customer SLA priority', 'Safety risk'],
  Custom: ['Factor 1', 'Factor 2', 'Factor 3', 'Factor 4', 'Factor 5', 'Factor 6'],
}
const templates: Record<string,Axes> = {
  'Insurance Claims': {categories:['property','liability'],actions:['approve','review'],factors:['claim_amount','coverage_match','loss_history']},
  'Invoice Matching': {categories:['purchase_order','exception'],actions:['match','review'],factors:['amount_match','receipt_match','supplier_history']},
  'Security Triage': {categories:['endpoint','identity'],actions:['escalate','monitor'],factors:['severity','asset_criticality','signal_quality']},
  'Field Service': {categories:['maintenance','repair'],actions:['schedule','dispatch'],factors:['urgency','travel_time','parts_availability']},
  Custom:{categories:[],actions:[],factors:[]},
}
const descriptions: Record<string, string> = {
  'Insurance Claims': 'Route property and liability claims by learned patterns',
  'Invoice Matching': 'Score purchase orders and exceptions against supplier history',
  'Security Triage': 'Prioritize endpoint and identity alerts by severity and criticality',
  'Field Service': 'Schedule and dispatch maintenance by urgency and parts availability',
  Custom: 'Define your own categories, actions, and factors',
}
const steps = ['Welcome','Create space','First score','Verify','Done']
const axesNames = ['categories','actions','factors'] as const
function factorLabel(template: string, factor: string, index: number) {
  if (template === 'Custom') return formatFactorName(factor)
  return templateFactorLabels[template]?.[index] ?? formatFactorName(factor)
}
type Score = {receipt_id:string; action:string; category:string; ranked:{action:string;distance:number}[]; confidence:number; tier:'SHADOW'|'PROPOSE'|'ACT'; entity_offset?:number; entity_count?:number; entity_stats?:{count?:number;mean?:number}|null}
type Verification = {verdict:string; learned:boolean; reason?:string}
type Observation = {id:string; at:string}
type Draft = {
  spaceId:string; spaceName:string; templateId:string; step:number
  values:Record<string,number>; scoreKey:string; receipt:Score|null; executed:string
  observation:Observation|null; verified:Verification|null
}
const draftSlot = 'jm.brain.onboarding.v1'

function readDraft(spaces: Space[]): Draft | null {
  try {
    const raw = sessionStorage.getItem(draftSlot)
    if (!raw) return null
    const draft: Draft = JSON.parse(raw)
    // Shell has already fetched every page of the signed-in tenant's active spaces.
    if (!spaces.some(s => s.id === draft.spaceId) || ![2, 3].includes(draft.step) ||
        !Object.hasOwn(templates, draft.templateId) || typeof draft.scoreKey !== 'string' ||
        (draft.step === 3 && !draft.receipt)) return null
    if (draft.receipt && (!draft.receipt.receipt_id || !Number.isFinite(draft.receipt.confidence) ||
        !Array.isArray(draft.receipt.ranked) || !draft.receipt.ranked.every(row => Number.isFinite(row.distance)))) return null
    if (!draft.values || !Object.values(draft.values).every(Number.isFinite)) return null
    return draft
  } catch { return null }
}

function saveDraft(draft: Draft | null) {
  try {
    if (draft) sessionStorage.setItem(draftSlot, JSON.stringify(draft))
    else sessionStorage.removeItem(draftSlot)
  } catch { /* Setup also works in tabs where browser storage is unavailable. */ }
}

function Chips({axis,values,set,disabled}:{axis:keyof Axes;values:string[];set:(v:string[])=>void;disabled:boolean}) {
  const [draft,edit]=useState('')
  const single = {categories:'category',actions:'action',factors:'factor'}[axis]
  const add=()=>{const v=draft.trim();if(v && !values.includes(v)){set([...values,v]);edit('')}}
  return <fieldset disabled={disabled}><legend>{axis}</legend><div className="adm-chips">{values.map(v=>
    <button type="button" className="adm-chip" aria-label={'Remove '+single+' '+v} key={v} onClick={()=>set(values.filter(x=>x!==v))}>{v} ×</button>)}</div>
    <div className="adm-row"><input aria-label={'New '+single} maxLength={128} value={draft} onChange={e=>edit(e.target.value)}
      onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();add()}}}/><button type="button" className="adm-button" disabled={!draft.trim() || values.includes(draft.trim())} onClick={add}>Add {single}</button></div>
  </fieldset>
}
export function OnboardingPage() {
  const [instance, restart] = useState(0)
  return <Wizard key={instance} startOver={() => {saveDraft(null); restart(n => n + 1)}} />
}

function Wizard({startOver}: {startOver: () => void}) {
  const {request}=useApi(), {spaces,setSpaces,refresh}=useAdminSpaces()
  const { state } = useLocation()
  const [draft] = useState(() => readDraft(spaces))
  const config = spaces.find(s => s.id === draft?.spaceId)?.config
  const [step,go]=useState(draft?.step ?? 0), [previous,setPrevious]=useState(0)
  const [template,choose]=useState(draft?.templateId ?? 'Insurance Claims'), [name,setName]=useState(config?.name ?? '')
  const [axes,setAxes]=useState<Axes>(() => ({
    categories: config?.categories ?? templates[template].categories,
    factors: config?.factors ?? templates[template].factors,
    actions: config?.actions ?? templates[template].actions,
  }))
  const [sid,setSid]=useState(draft?.spaceId ?? '')
  const [values,setValues]=useState<Record<string,number>>(draft?.values ?? {})
  const [receipt,setReceipt]=useState<Score|null>(draft?.receipt ?? null), [executed,setExecuted]=useState(draft?.executed ?? '')
  const [verified,setVerified]=useState<Verification|null>(draft?.verified ?? null)
  const [scoreKey,setScoreKey]=useState(() => draft?.scoreKey ?? crypto.randomUUID())
  const [observation,setObservation]=useState<Observation|null>(draft?.observation ?? null)
  useEffect(() => {
    if (!sid || step === 4) saveDraft(null)
    else saveDraft({step:Math.max(2,step), spaceId:sid, spaceName:name, templateId:template,
      values, scoreKey, receipt, executed, observation, verified})
  }, [step, sid, name, template, values, scoreKey, receipt, executed, observation, verified])
  const [busy,setBusy]=useState(false), [error,setError]=useState('')
  const valid=!!name.trim() && axes.categories.length>=1 && axes.actions.length>=2 && axes.factors.length>=3
  function move(n:number){setError('');go(n)}
  function done(){setPrevious(step);move(4);refresh()}
  async function run(fn:()=>Promise<void>) {
    if(busy)return
    setError('');setBusy(true)
    try {await fn()} catch(e){setError(e instanceof Error ? e.message : 'Unable to complete this step. Please retry.')}
    finally {setBusy(false)}
  }
  async function create(){
    if(sid){move(2);return}
    const space=await request<{id:string;config:{name:string}}>('spaces',post({name:name.trim(),...axes,oracle_policy:'team_review_v1'}))
    setSid(space.id);setSpaces(old=>[...(old || []).filter(s=>s.id!==space.id),space]);move(2)
  }
  async function score(){
    const factors=Object.fromEntries(axes.factors.map(f=>[f,values[f]??0.5]))
    const result=await request<Score>('spaces/'+sid+'/score',post({category:axes.categories[0],reference:{reference_id:scoreKey},factors},scoreKey))
    setReceipt(result);setExecuted('')
  }
  async function verify(){
    if(!receipt || !executed)return
    const obs=observation ?? {id:crypto.randomUUID(),at:new Date().toISOString()};setObservation(obs)
    const result=await request<Verification>('spaces/'+sid+'/verify',post({receipt_id:receipt.receipt_id,
      evidence_id:obs.id,observed_at:obs.at,executed_action:executed},obs.id))
    setVerified(result)
  }
  const back=()=>move(step===4 ? previous : step-1)
  return <div className="adm-page adm-wizard"><header><h1>Onboarding</h1></header>
    <ol className="adm-stepper" aria-label="Setup progress">{steps.map((label,i)=>{
      const complete=i<step && (i<2 || (i===2?!!receipt:!!verified))
      return <li key={label} aria-current={i===step?'step':undefined} className={complete?'complete':''}>
        <b>{complete?'✓':i+1}</b>{label}</li>
    })}</ol>
    <section className="adm-card adm-step">
      {step===0 && <><h2>Enterprise Brain learns from your team's decisions</h2>
        <p>You're about to create your first decision space — a workspace where the system learns from verified expert decisions. Pick a template that matches your domain, or start custom.</p>
        <h3>Your tenant API key</h3><p>{state?.registered ? 'Account created. Save your owner key to reconnect from another device.' : 'Save this key to reconnect from another device.'}</p><CurrentKey/>
        <details><summary>Install the Python SDK</summary><code>{installCommand}</code> <CopyButton label="Copy install command" value={installCommand}/></details>
        <ul className="adm-values">{[
          ['M12 5C8 0 3 4 4 8c-4 2-3 8 1 9 0 4 5 6 7 2V5Zm0 0c4-5 9-1 8 3 4 2 3 8-1 9 0 4-5 6-7 2M6 9l2 2m10-2-2 2','Score decisions with verified learning'],
          ['M3 8h15m-4-4 4 4-4 4M21 16H6m4-4-4 4 4 4','Transfer expertise across teams'],
          ['M12 2l8 3v6c0 6-4 9-8 11-4-2-8-5-8-11V5l8-3Zm-4 10 3 3 5-6','Conservation law ensures safe automation'],
        ].map(([path,label])=><li key={label}><span><svg viewBox="0 0 24 24" aria-hidden="true"><path d={path}/></svg></span>{label}</li>)}</ul>
        <button className="action" onClick={()=>move(1)}>Get Started</button></>}
      {step===1 && <><h2>Create your first space</h2><form onSubmit={e=>{e.preventDefault();void run(create)}}>
        <label>Space name<input required maxLength={128} value={name} disabled={!!sid || busy} onChange={e=>setName(e.target.value)} /></label>
        <label>Template<select aria-describedby="template-description" value={template} disabled={!!sid || busy} onChange={e=>{choose(e.target.value);setAxes(templates[e.target.value]);setValues({})}}>
          {Object.keys(templates).map(v=><option key={v}>{v}</option>)}</select></label>
        <p id="template-description">{descriptions[template]}</p>
        <p>With team review, your team verifies what actually happened before that outcome can contribute to learning.</p>
        {template==='Custom' ? <><p>Add at least one category, two actions and three factors.</p>{axesNames.map(k=><Chips key={k} axis={k} values={axes[k]} disabled={!!sid || busy}
          set={list=>setAxes({...axes,[k]:list})}/>)}</> : <dl className="adm-axes">{axesNames.map(k=><div key={k}><dt>{k}</dt><dd>{axes[k].map(k === 'factors' ? formatFactorName : value => value).join(' · ')}</dd></div>)}</dl>}
        <button className="action" disabled={!valid || busy}>{sid?'Continue':'Create Space'}</button></form></>}
      {step===2 && <><h2>Score a decision</h2><p>{name} · Category <strong>{axes.categories[0]}</strong></p>
        <p>Score one case in this category. Move each factor from 0 (low) to 1 (high) based on the evidence for that case.</p>
        {axes.factors.map((f, i)=><label key={f}>{factorLabel(template, f, i)}<output>{(values[f]??0.5).toFixed(2)}</output>
          <input type="range" min="0" max="1" step="0.01" value={values[f]??0.5} disabled={busy || !!receipt}
            onChange={e=>{setValues({...values,[f]:Number(e.target.value)});setScoreKey(crypto.randomUUID())}} /></label>)}
        {receipt ? <><div className="adm-result"><div className="adm-heading"><h3>Recommended action · {receipt.action}</h3><TierBadge tier={receipt.tier}/></div>
          <p>Confidence {(receipt.confidence*100).toFixed(1)}%</p><dl className="adm-axes">{receipt.ranked.map(r=><div key={r.action}><dt>{r.action}</dt><dd>Distance {r.distance.toFixed(3)}</dd></div>)}</dl></div>
          <EntityMemoryProvenance snapshot={receipt} />
          {receipt.tier==='SHADOW' && <p>This is a SHADOW recommendation — the system is learning your team's patterns.</p>}
          <button className="action" onClick={()=>move(3)}>Continue to verification</button></> :
          <button className="action" disabled={busy} onClick={()=>run(score)}>Score</button>}</>}
      {step===3 && receipt && <><h2>Verify the outcome</h2><p>{receipt.category} · Recommended <strong>{receipt.action}</strong></p>
        <label>What actually happened?<select disabled={!!verified || busy} value={executed} onChange={e=>{setExecuted(e.target.value);setObservation(null)}}>
          <option value="" disabled>Select the observed action</option>
          {axes.actions.map(a=><option key={a}>{a}</option>)}</select></label>
        {verified ? <><div className="adm-result"><h3>{verified.verdict}</h3><p>Learned: {String(verified.learned)}</p></div>
          <p>{verified.learned ? 'Verification recorded — scoring updated for this category.' :
            'Verification recorded — the conservation gate requires more evidence before updating scoring.'}</p>
          {verified.reason && <p>{verified.reason}</p>}
          <Link to={detailPath(sid) + '#gate'}>View gate progress for {receipt.category} →</Link>
          <button className="action" onClick={done}>Finish setup</button></> : <button className="action" disabled={busy || !executed} onClick={()=>run(verify)}>Verify</button>}</>}
      {step===4 && <><span className="adm-check" aria-hidden="true">✓</span><h2>Your Enterprise Brain is set up</h2>
        <h3>{name}</h3><p>Factors · {axes.factors.map(formatFactorName).join(', ')}</p><CurrentKey/>
        <div className="adm-links"><Link className="action" to="/" state={{ createdSpaceId: sid }}>Dashboard</Link><a href="/jm/docs" target="_blank" rel="noopener noreferrer">API Docs ↗</a>
          <Link to={'/spaces/'+sid+'/expert'}>Expert Panel</Link></div>
        <p>Invite an expert to review outcomes in your <Link to={'/spaces/'+sid+'/expert'}>space’s expert panel</Link>.</p>
        <code>{installCommand}</code> <CopyButton label="Copy install command" value={installCommand}/></>}
      {error && <p role="alert">{error}</p>}
      {sid && step < 4 && <button type="button" className="text-btn" disabled={busy} onClick={startOver}>Start over</button>}
      {step>0 && <div className="adm-step-nav"><button className="adm-button" disabled={busy} onClick={back}>Back</button>
        {(step===2 || step===3) && !verified && <button className="text-btn" disabled={busy} onClick={done}>Skip for now</button>}</div>}
    </section>
  </div>
}
