import { Link } from 'react-router-dom'
import type { Space } from '../workspace'
import { ApiError } from '../components/shared/ApiProvider'
import { detailPath, spacePath, useRead, useReads } from './data'
import { Failure, Panel } from './panels'

type Quality = {overall_accuracy:number; psi:number; alert:boolean}
type Report = Quality & {by_category:Record<string,Quality>; by_entity:Record<string,Quality>}
const path = (id:string) => spacePath(id)+'/drift'
const percent = (fraction:number) => (fraction*100).toFixed(1)+'%'

function Psi({value}:{value:number}) {
  const [label,color] = value>.25 ? ['Significant','danger'] : value>.10 ? ['Moderate','warning'] : ['Stable','success']
  return <span className="pill" style={{color:'var(--'+color+')'}}>PSI {value.toFixed(3)} · {label}</span>
}

export function DriftSummary({spaces}:{spaces:Space[]}) {
  const query = useReads<Report>(spaces.map(s=>path(s.id)))
  return <Panel title="Drift Monitor">{query.loading && 'Loading drift reports…'}
    {query.rows.map(({data,error},i)=><p key={spaces[i].id}>
      <Link to={detailPath(spaces[i].id)+'#drift'}>{spaces[i].config.name}</Link>{' · '}
      {error ? 'Report unavailable' : data?.by_category && Object.keys(data.by_category).length
        ? <>{percent(data.overall_accuracy)} rolling accuracy · <Psi value={data.psi}/></> : 'Awaiting verified outcomes'}
    </p>)}</Panel>
}

export function DriftPanel({id}:{id:string}) {
  const current = useRead<Report>(path(id))
  const history = useRead<{history:Quality[]}>(path(id)+'/history?window=20')
  const report = current.data
  const trend = history.data?.history?.slice(-20) ?? []
  const alerts = report ? [
    ...(report.alert ? ['Space-wide drift'] : []),
    ...Object.entries(report.by_category).filter(([,v])=>v.alert).map(([k])=>'Category · '+k),
    ...Object.entries(report.by_entity).filter(([,v])=>v.alert).map(([k])=>'Entity · '+k)
  ] : []
  if (current.error instanceof ApiError && current.error.status===403)
    return <Panel title="Drift Monitor">Drift monitoring requires Business or Enterprise access.</Panel>
  return <Panel title="Drift Monitor">{current.error ? <Failure retry={current.retry}/> : !report ? 'Loading drift report…' :
    !Object.keys(report.by_category).length ? 'Awaiting verified outcomes' : <>
    <p>Rolling accuracy <strong>{percent(report.overall_accuracy)}</strong> · <Psi value={report.psi}/></p>
    <h3>Recent rolling accuracy</h3>
    {history.error ? <Failure retry={history.retry}/> : trend.length ? <svg viewBox="0 0 400 100" role="img"
      aria-label={'Rolling accuracy by window: '+trend.map(r=>percent(r.overall_accuracy)).join(', ')}
      style={{width:'100%',maxWidth:640,color:'var(--accent-ink)'}}>
      {trend.map((r,i)=><rect key={i} x={i*20} y={98-96*r.overall_accuracy} width="16" height={1+96*r.overall_accuracy}
        fill="currentColor"><title>Window {i+1} · {percent(r.overall_accuracy)}</title></rect>)}</svg> : 'Awaiting history'}
    <h3>Category accuracy</h3><ul>{Object.entries(report.by_category).map(([name,r])=>
      <li key={name}>{name} · {percent(r.overall_accuracy)}</li>)}</ul>
    <h3>Active alerts</h3>{alerts.length ? <ul>{alerts.map(a=><li key={a}>{a}</li>)}</ul> : <p>No active alerts.</p>}
  </>}</Panel>
}
