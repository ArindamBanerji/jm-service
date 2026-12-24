import { Link } from 'react-router-dom'
import { GateStatusBadge } from '../components/shared/GateStatusBadge'
import type { Space } from '../workspace'
import { detailPath, fmt, percent, spacePath, stamp, useRead, useTenant, type Gates, type Overview } from './data'
import { Failure } from './panels'

function SpaceRow({ space }: { space: Space }) {
  const path = spacePath(space.id)
  const stats = useRead<Overview>(path + '/dashboard?summary_only=true')
  const gates = useRead<Gates>(path + '/gate')
  const pending = stats.data ? Math.max(0, stats.data.total_decisions - stats.data.verified) : null
  return <tr>
    <th scope="row"><Link to={detailPath(space.id)}>{space.config.name}</Link></th>
    {stats.error ? <td colSpan={4}><Failure text="Metrics unavailable" retry={stats.retry}/></td> : <>
      <td>{fmt(stats.data?.total_decisions)}</td>
      <td>{fmt(stats.data?.verified)}</td>
      <td>{percent(stats.data?.accuracy)}</td>
      <td>{pending != null && pending > 0
        ? <Link to={detailPath(space.id) + '/expert'}>Pending: {fmt(pending)}</Link>
        : pending == null ? '—' : 'Pending: 0'}</td>
    </>}
    <td>{gates.error ? <Failure text="Gate status unavailable" retry={gates.retry}/> :
      gates.data?.categories.length ? gates.data.categories.map(g =>
        <div key={g.category}>{g.category} <GateStatusBadge status={g.status}/></div>) : '—'}</td>
    <td><time dateTime={space.created_at}>{stamp(space.created_at)}</time></td>
  </tr>
}

export function SpaceListPage() {
  const { spaces } = useTenant()
  return <div className="product">
    <header className="page-heading"><h1>Spaces</h1><Link className="action" to="/onboarding">Create space</Link></header>
    {spaces.length ? <div className="ui-panel scroll-table"><table aria-label="Decision spaces">
      <thead><tr>{['Name', 'Decisions', 'Verified', 'Accuracy', 'Pending review', 'Gate status', 'Created date'].map(label =>
        <th scope="col" key={label}>{label}</th>)}</tr></thead>
      <tbody>{spaces.map(space => <SpaceRow key={space.id} space={space}/>)}</tbody>
    </table></div> : <p>Create your first decision space to start scoring decisions.</p>}
  </div>
}
