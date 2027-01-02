import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, NavLink, Navigate, Outlet, useLocation } from 'react-router-dom'
import { RegistrationSuccess, rgiHome } from '../pages/RegistrationSuccess'
import { Icon, type IconName } from './Icon'
import { TopBar } from './TopBar'
import { ApiError, KeyPrompt, RegistrationForm, useApi } from './shared/ApiProvider'
import { ErrorBoundary } from './shared/ErrorBoundary'
import { LoadingSkeleton } from './shared/LoadingSkeleton'
import { AdminSpaces } from '../pages/adminShared'
import { useWorkspace } from '../workspace'

function Sidebar({ spaces, usage, close }: Pick<ReturnType<typeof useWorkspace>, 'spaces' | 'usage'> & { close?: () => void }) {
  const { pathname } = useLocation()
  const [expanded, setExpanded] = useState(() => pathname.startsWith('/spaces/') && !matchMedia('(width = 768px)').matches)
  useEffect(() => {
    const rail = matchMedia('(width = 768px)')
    const closeFlyout = () => { if (rail.matches) setExpanded(false) }
    closeFlyout()
    rail.addEventListener('change', closeFlyout)
    return () => rail.removeEventListener('change', closeFlyout)
  }, [pathname])
  function item(to: string, icon: IconName, title: string) {
    return <NavLink to={to} end={to === '/'} title={title} aria-label={title} onClick={close} className="nav-link">
      <Icon name={icon} /><span className="nav-label">{title}</span>
    </NavLink>
  }
  const id = usage?.tenant_id
  const [copyStatus, setCopyStatus] = useState('')
  const tenant = (usage?.tenant_name !== id && usage?.tenant_name) || (id && id.length > 8 ? id.slice(0, 8) + '…' : id) || 'Workspace'
  const amount = usage ? usage.scored.toLocaleString() + (usage.quota === null ? '' : ' / ' + usage.quota.toLocaleString()) : '—'
  return <div className="sidebar-body">
    <div className="brand-row">
      <a className="brand rgi-brand" href={rgiHome} aria-label="RGI home">RGI</a>
      <span className="wordmark">Enterprise Brain</span>
      {close && <button className="icon-btn drawer-close" onClick={close} aria-label="Close navigation"><Icon name="close" /></button>}
    </div>
    <nav aria-label="Main navigation" className="main-nav">
      <div className="group-label">Workspace</div>
      {item('/', 'dashboard', 'Dashboard')}
      <div className="space-row">{item('/spaces', 'spaces', 'Spaces')}
        {!!spaces?.length && <button className="space-toggle" aria-expanded={expanded} aria-controls="space-list"
          aria-label={expanded ? 'Collapse spaces' : 'Expand spaces'} onClick={() => setExpanded(v => !v)}><Icon name="chevron" /></button>}
      </div>
      {expanded && !!spaces?.length && <div className="subnav" id="space-list">{spaces.map(s =>
        <NavLink key={s.id} to={'/spaces/' + encodeURIComponent(s.id)} onClick={close}>{s.config.name}</NavLink>)}</div>}
      {item(pathname.match(/^\/spaces\/[^/]+/)?.[0].concat('/expert') ?? '/expert', 'expert', 'Expert Panel')}
      <div className="nav-divider" />
      <div className="group-label">Manage</div>
      {item('/integrations', 'brand', 'Integrations')}
      {item('/keys', 'tenant', 'API Keys')}
      <a className="nav-link" href="#pricing" onClick={close} title="Pricing"><Icon name="tenant" /><span className="nav-label">Pricing</span></a>
      {item('/settings', 'settings', 'Settings')}
      {item('/billing', 'tenant', 'Billing')}
      <a className="nav-link" href="/jm/docs" target="_blank" rel="noopener noreferrer" title="API Docs" aria-label="API Docs">
        <Icon name="external" /><span className="nav-label">Docs</span>
      </a>
      <a className="nav-link" href="/docs/quickstart.html" title="Developer Docs" aria-label="Developer Docs">
        <Icon name="external" /><span className="nav-label">Developer Docs</span>
      </a>
    </nav>
    <footer className="tenant" title={tenant + ' · Monthly decisions: ' + amount}>
      <div className="tenant-heading"><span className="tenant-icon"><Icon name="tenant" /></span>
        <div className="tenant-identity"><small>Tenant</small><strong>{tenant}</strong></div>
        {id && <button className="tenant-copy quiet" aria-label="Copy tenant ID" onClick={async () => {
          try { await navigator.clipboard.writeText(id); setCopyStatus('Copied') }
          catch { setCopyStatus('Copy unavailable') }
        }}>{copyStatus || 'Copy'}</button>}</div>
      <div className="usage"><span>Monthly decisions</span><b>{amount}</b></div>
      {usage?.quota != null && usage.quota > 0 && <progress aria-label="Monthly decision usage" value={usage.scored} max={usage.quota} />}
    </footer>
  </div>
}

export function Shell() {
  const { apiKey, setApiKey } = useApi()
  const { spaces, setSpaces, usage, usageError, error, retry } = useWorkspace()
  const { pathname, state } = useLocation()
  const createdSpace = pathname === '/' && spaces?.find(s => s.id === state?.createdSpaceId)
  const drawer = useRef<HTMLDialogElement>(null)
  const [mobile, setMobile] = useState(() => matchMedia('(width < 768px)').matches)
  useEffect(() => {
    const media = matchMedia('(width < 768px)')
    const update = () => setMobile(media.matches)
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [])
  useEffect(() => { drawer.current?.close() }, [pathname])
  let content: ReactNode
  if (!apiKey) return <div className="public-entry">
    <header className="public-header"><a className="rgi-brand" href={rgiHome} aria-label="RGI home">RGI</a>
      <nav aria-label="Main navigation"><NavLink to="/" end>Dashboard</NavLink><NavLink to="/spaces">Spaces</NavLink>
        <NavLink to="/integrations">Integrations</NavLink><NavLink to="/keys">API Keys</NavLink><a href="/jm/docs">Docs</a><a href="#pricing">Pricing</a></nav></header>
    <main id="main">{pathname === '/onboarding' ? <RegistrationForm /> : <KeyPrompt />}</main>
    <footer className="public-footer"><a href={rgiHome}>rgi.dakshineshwari.net</a></footer>
  </div>
  if (pathname === '/onboarding' && state?.registered) content = <RegistrationSuccess />
  else if (error && (!spaces || error instanceof ApiError && [401, 403].includes(error.status))) content = <section className="message" role="alert"><h1>Workspace temporarily unavailable</h1><LoadingSkeleton variant="card" />
    <p>{error instanceof ApiError && error.status === 401 ? 'Check your tenant API key.' : 'Try connecting to your workspace again.'}</p>
    <button className="action retry-button" onClick={retry}>Retry</button>
    <button className="text-btn" onClick={() => setApiKey('')}>Change API key</button>
  </section>
  else if (!spaces) content = <div className="message" role="status" aria-label="Loading workspace"><LoadingSkeleton variant="card" /></div>
  else if (!spaces.length && /^\/spaces\/[^/]+/.test(pathname)) content = <Navigate to="/onboarding" replace />
  else content = <AdminSpaces.Provider value={{ spaces, setSpaces, refresh: retry }}>{error && <p role="status">Showing previously loaded spaces. <button className="quiet retry-button" onClick={retry}>Retry</button></p>}
    <Outlet context={{ spaces, usage, usageError, retry }} /></AdminSpaces.Provider>

  return <div className="frame">
    <a className="skip" href="#main">Skip to content</a>
    {mobile ? <dialog className="drawer" aria-label="Workspace navigation" ref={drawer}
      onClick={e => { if (e.target === drawer.current) drawer.current?.close() }}>
      <Sidebar spaces={spaces} usage={usage} close={() => drawer.current?.close()} />
    </dialog> : <aside className="sidebar"><Sidebar spaces={spaces} usage={usage} /></aside>}
    <div className="work-area">
      <TopBar spaces={spaces} cohortAccess={!!usage?.plan && ['pro', 'business', 'enterprise'].includes(usage.plan)} openMenu={() => drawer.current?.showModal()} />
      <main id="main" tabIndex={-1}><ErrorBoundary key={pathname}>{createdSpace && <p className="adm-created" role="status">Created <Link to={'/spaces/' + createdSpace.id}>{createdSpace.config.name}</Link></p>}{content}</ErrorBoundary></main>
    </div>
  </div>
}
