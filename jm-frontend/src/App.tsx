import { BrowserRouter, Link, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { ExpertPanelPage } from './pages/ExpertPanelPage'
import { DashboardPage } from './pages/DashboardPage'
import { SpaceDetailPage } from './pages/SpaceDetailPage'
import { DataScope } from './pages/data'
import './styles/workspace.css'
import { SettingsPage } from './pages/SettingsPage'
import { BillingPage } from './pages/BillingPage'
import { OnboardingPage } from './pages/OnboardingPage'
import './styles/admin.css'
import { RecoveryPage } from './pages/RecoveryPage'
import { CurrentKey } from './pages/adminShared'
import { Shell } from './components/Shell'
import { SpaceListPage } from './pages/SpaceListPage'
import { ApiProvider, useApi } from './components/shared/ApiProvider'
import { ErrorBoundary } from './components/shared/ErrorBoundary'

const entryRoutes: Record<string, string> = {
  '#dashboard': '/', '#onboarding': '/onboarding', '#spaces': '/spaces',
  '#keys': '/keys', '#settings': '/settings', '#billing': '/billing',
}

function WorkspaceRoutes() {
  const { apiKey } = useApi()
  const { pathname, hash, search } = useLocation()
  const query = new URLSearchParams(search)
  if (pathname === '/recover') return <RecoveryPage />
  if (query.has('token') || query.has('recovery_token')) return <Navigate to={{pathname: '/recover', search}} replace />
  if (pathname === '/' && entryRoutes[hash]) {
    return <Navigate to={{ pathname: entryRoutes[hash], search }} replace />
  }
  return <Routes><Route element={<DataScope key={apiKey}><Shell /></DataScope>}>
    <Route index element={<DashboardPage />} />
    <Route path="spaces" element={<SpaceListPage />} />
    <Route path="spaces/:id" element={<SpaceDetailPage />} />
    <Route path="spaces/:id/entities" element={<SpaceDetailPage section="entities" />} />
    <Route path="spaces/:id/expert" element={<ExpertPanelPage />} />
    <Route path="expert" element={<ExpertPanelPage />} />
    <Route path="keys" element={<section className="adm-page"><h1>API Keys</h1>
      <section className="adm-card"><h2>Current workspace key</h2><CurrentKey />
      <p>Use this key to connect your SDK to this workspace.</p><Link to="/settings">Manage keys in Settings</Link></section></section>} />
    <Route path="settings" element={<SettingsPage />} />
    <Route path="billing" element={<BillingPage />} />
    <Route path="onboarding" element={<OnboardingPage />} />
    <Route path="*" element={<section className="message"><h1>Page not found</h1><Link to="/">Back to dashboard</Link></section>} />
  </Route></Routes>
}
export default function App() {
  return <ErrorBoundary><ApiProvider><BrowserRouter basename={import.meta.env.BASE_URL}>
    <WorkspaceRoutes />
  </BrowserRouter></ApiProvider></ErrorBoundary>
}
