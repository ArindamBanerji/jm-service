import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link, matchPath, useLocation } from 'react-router-dom'
import { Icon } from './Icon'
import { readPreference, writePreference } from './shared/ApiProvider'
import type { Space } from '../workspace'
import { useSpaceAlerts } from '../pages/data'

type Props = { spaces: Space[] | null; cohortAccess: boolean; openMenu: () => void }

function useTheme() {
  const [preference, setPreference] = useState(() => readPreference('jm.brain.theme'))
  const [systemDark, setSystemDark] = useState(() => matchMedia('(prefers-color-scheme: dark)').matches)
  useEffect(() => {
    const media = matchMedia('(prefers-color-scheme: dark)')
    const change = () => setSystemDark(media.matches)
    media.addEventListener('change', change)
    return () => media.removeEventListener('change', change)
  }, [])
  const theme = preference === 'dark' || preference === 'light' ? preference : systemDark ? 'dark' : 'light'
  useLayoutEffect(() => { document.documentElement.dataset.theme = theme }, [theme])
  const next = theme === 'light' ? 'dark' : 'light'
  return { theme, next, toggle: () => { writePreference('jm.brain.theme', next); setPreference(next) } }
}

const titles: Record<string, string> = { expert: 'Expert Panel', billing: 'Billing' }
const tabs: Record<string, string> = {
  overview: 'Overview', decisions: 'Decisions', gate: 'Gate', feedback: 'Feedback', chains: 'Chains',
  transfers: 'Transfers', entities: 'Entities', drift: 'Drift', scavenging: 'Expertise', cohorts: 'Cohorts',
}
function Breadcrumbs({ spaces }: Pick<Props, 'spaces'>) {
  const { pathname, hash } = useLocation()
  if (pathname === '/onboarding' || pathname === '/settings') return null
  const detail = matchPath('/spaces/:id/*', pathname)
  const crumbs: { title: string; path: string }[] = [{ title: 'Dashboard', path: '/' }]
  if (pathname === '/spaces') {
    crumbs.push({ title: 'Spaces', path: '/spaces' })
  } else if (detail) {
    const id = detail.params.id!
    const spacePath = '/spaces/' + encodeURIComponent(id)
    crumbs.push({ title: 'Spaces', path: '/spaces' })
    crumbs.push({ title: spaces?.find(s => s.id === id)?.config.name ?? id, path: spacePath })
    const current = detail.params['*'] === 'expert'
      ? 'Expert Panel'
      : tabs[hash.slice(1) || detail.params['*'] || 'overview']
    if (current) crumbs.push({ title: current, path: pathname + hash })
  } else if (pathname !== '/') {
    const title = titles[pathname.replace(/^\/|\/$/g, '')]
    if (title) crumbs.push({ title, path: pathname })
  }
  return <nav aria-label="Breadcrumb" className="crumbs"><ol>
    {crumbs.map(({ title, path }, i) => <li key={path}>
      {i > 0 && <Icon name="chevron" />}
      {i === crumbs.length - 1 ? <span aria-current="page">{title}</span> : <Link to={path}>{title}</Link>}
    </li>)}
  </ol></nav>
}

export function TopBar({ spaces, cohortAccess, openMenu }: Props) {
  const { theme, next, toggle } = useTheme()
  const notices = useSpaceAlerts(cohortAccess ? spaces ?? [] : [])
  const alerts = notices.available ? notices.alerts : null
  const [open, setOpen] = useState(false)
  const panel = useRef<HTMLDivElement>(null)
  const bell = useRef<HTMLButtonElement>(null)
  const { pathname } = useLocation()
  useEffect(() => { setOpen(false) }, [pathname])
  useEffect(() => {
    if (!open) return
    const outside = (e: PointerEvent) => { if (!panel.current?.contains(e.target as Node)) setOpen(false) }
    const escape = (e: KeyboardEvent) => { if (e.key === 'Escape') { setOpen(false); bell.current?.focus() } }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    return () => { document.removeEventListener('pointerdown', outside); document.removeEventListener('keydown', escape) }
  }, [open])

  return <header className="topbar">
    <button className="icon-btn hamburger" aria-label="Open navigation" aria-haspopup="dialog" onClick={openMenu}><Icon name="menu" /></button>
    <Breadcrumbs spaces={spaces} />
    <div className="tools">
      <button className="icon-btn" onClick={toggle} title={'Switch to ' + next + ' theme'} aria-label={'Switch to ' + next + ' theme'}>
        <Icon name={theme === 'light' ? 'moon' : 'sun'} />
      </button>
      {alerts !== null && <div ref={panel} className="alerts">
        <button className="icon-btn" ref={bell} aria-label={'Notifications, ' + alerts.length + ' active alerts'}
          aria-expanded={open} onClick={() => setOpen(v => !v)}><Icon name="bell" />
          {alerts.length > 0 && <span className="count">{alerts.length}</span>}
        </button>
        {open && <section className="alert-menu" aria-label="Recent alerts"><h2>Recent alerts</h2>
          {alerts.length === 0 ? <p>No active alerts</p> : <ul>{alerts.slice(0, 10).map((a, i) =>
            <li key={i}><Link to={'/spaces/' + encodeURIComponent(a.space.id) + '#cohorts'} onClick={() => setOpen(false)}>
              <strong>{a.alert_type.replaceAll('_', ' ')}</strong>
              <span>{a.space.config.name} · {a.category || a.agent_id}</span>
            </Link></li>)}</ul>}
        </section>}
      </div>}
    </div>
  </header>
}
