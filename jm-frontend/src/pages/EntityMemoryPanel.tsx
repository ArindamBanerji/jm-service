import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, useApi } from '../components/shared/ApiProvider'
import type { Space } from '../workspace'
import { detailPath, spacePath, stamp, useRead, useReads } from './data'
import { Failure, Panel } from './panels'

type Row = { entity_id: string; count: number; mean: number; offset: number; last_updated: string; status: string }
type Catalog = { entities: Row[] }
type Detail = Row & { trend: number[]; shrinkage_weight: number; step_change: { recommendation: string } }
const shifted = (r: Row) => r.status === 'reset_recommended'
const listPath = (id: string) => spacePath(id) + '/entity-memory'

export function MemorySummary({ spaces }: { spaces: Space[] }) {
  const query = useReads<Catalog>(spaces.map(s => listPath(s.id)))
  const rows = query.rows.flatMap((result, i) => (result.data?.entities ?? []).map(row => ({row, space: spaces[i]})))
  const alerts = rows.filter(x => shifted(x.row)).length
  return <Panel title="Entity Memory">{query.loading ? 'Loading entities…' : query.rows.some(r => r.error instanceof ApiError && r.error.status === 403)
    ? <p>Your account does not have access to Entity Memory.</p> : query.rows.some(r => r.error)
    ? <Failure retry={query.retry}/> : <>
    <p>{rows.length} {rows.length === 1 ? "entity" : "entities"} tracked {alerts > 0 && <span className="pill danger">{alerts} active {alerts === 1 ? "alert" : "alerts"}</span>}</p>
    <ol>{rows.sort((a,b) => b.row.count-a.row.count).slice(0,5).map(({row,space}) =>
      <li key={space.id + '/' + row.entity_id}><Link to={detailPath(space.id)+'/entities'}>{row.entity_id}</Link> · {space.config.name} · {row.count} quality-bearing observations</li>)}</ol>
  </>}</Panel>
}

function EntityDetail({ id, name, refresh }: {id:string; name:string; refresh:()=>void}) {
  const path = listPath(id) + '/' + encodeURIComponent(name)
  const detail = useRead<Detail>(path)
  const { request } = useApi()
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function reset() {
    setBusy(true)
    try {
      await request(spacePath(id)+'/entities/'+encodeURIComponent(name)+'/reset', {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({confirm:true})
      })
      setConfirm(false)
      setError('')
      detail.retry()
      refresh()
    } catch { setError('Reset failed. You can retry.') } finally { setBusy(false) }
  }
  const row = detail.data
  return <Panel title={name}>{detail.error ? <Failure retry={detail.retry}/> : !row ? 'Loading detail…' : <>
    <p>Offset {row.offset.toFixed(3)} · Local weight n/(n+κ) {row.shrinkage_weight.toFixed(2)} · example: at n=47, κ=5: 90.4% local</p>
    <p>Step-change status · {row.step_change.recommendation.replace(/_/g,' ')}</p>
    <h3>Recent verified quality</h3>
    {row.trend.length ? <svg viewBox="0 0 200 56" style={{maxWidth:400,width:'100%'}} role="img" aria-label={'Quality trend: '+row.trend.join(', ')}>
      {row.trend.map((v,i)=><rect key={i} x={i*10} y={52-50*v} width="8" height={1+50*v} fill="currentColor"><title>{v}</title></rect>)}</svg> : <p>No verified qualities yet.</p>}
    {row.step_change.recommendation === 'reset_recommended' && !confirm && <button onClick={()=>setConfirm(true)}>Reset entity memory</button>}
    {confirm && <div role="alertdialog" aria-label="Confirm entity reset"><p>Clear accumulated quality for {name} and start from zero?</p>
      <button disabled={busy} onClick={()=>void reset()}>Confirm reset</button> <button disabled={busy} onClick={()=>setConfirm(false)}>Cancel</button></div>}
    {error && <p role="alert">{error}</p>}
  </>}</Panel>
}

const columns = ['entity_id','count','mean','offset','last_updated'] as const
export function EntityMemoryPanel({id}:{id:string}) {
  const list = useRead<Catalog>(listPath(id))
  const [name,select] = useState('')
  const [sort,setSort] = useState<typeof columns[number]>('count')
  const [asc,setAsc] = useState(false)
  const rows = [...(list.data?.entities ?? [])].sort((a,b)=>{
    const x=a[sort], y=b[sort]
    return (x<y?-1:x>y?1:0)*(asc?1:-1)
  })
  return <><Panel title="Entities">{list.error ? <Failure retry={list.retry}/> : list.loading ? 'Loading entities…' :
    rows.length ? <div style={{overflowX:'auto',maxWidth:'100%'}}><table><thead><tr>{columns.map((c,i)=>
    <th key={c} aria-sort={sort===c?(asc?'ascending':'descending'):'none'}><button onClick={()=>{setSort(c);setAsc(sort===c?!asc:true)}}>{['Name','Quality-bearing observations','Mean','Offset','Last updated'][i]}</button></th>)}</tr></thead>
    <tbody>{rows.map(r=><tr key={r.entity_id}><td><button onClick={()=>select(r.entity_id)}>{r.entity_id}</button> {shifted(r)&&<span className="pill danger">Quality shift</span>}</td>
      <td>{r.count}</td><td>{r.mean.toFixed(2)}</td><td>{r.offset.toFixed(3)}</td><td>{stamp(r.last_updated)}</td></tr>)}</tbody></table></div> : <p>No tracked entities yet.</p>}</Panel>
    {name && <EntityDetail key={id+name} id={id} name={name} refresh={list.retry}/>}</>
}
