import { BrowserRouter, Link, Route, Routes } from 'react-router-dom'
import { DashboardPage } from './pages/DashboardPage'
import { SpaceDetailPage } from './pages/SpaceDetailPage'
import { DataScope } from './pages/data'
import './styles/workspace.css'
import { SettingsPage } from './pages/SettingsPage'
import { OnboardingPage } from './pages/OnboardingPage'
import './styles/admin.css'
import { Shell } from './components/Shell'
import { Icon, type IconName } from './components/Icon'
import { ApiProvider, useApi } from './components/shared/ApiProvider'
import { ErrorBoundary } from './components/shared/ErrorBoundary'
import { LoadingSkeleton } from './components/shared/LoadingSkeleton'

type PlaceholderProps = { title: string; issue: number; icon: IconName; variant: 'chart' | 'table' | 'card' | 'text' }
function Placeholder({ title, issue, icon, variant }: PlaceholderProps) {
  return <section className="placeholder">
    <div className="placeholder-icon"><Icon name={icon} /></div>
    <h1>{title}<span className="release"><span className="sr-only"> — </span>coming in JM-UI-{issue}</span></h1>
    <div className="preview"><LoadingSkeleton variant={variant} /></div>
  </section>
}

function SpaceListPage() { return <Placeholder title="Spaces" issue={2} icon="spaces" variant="table" /> }
function ExpertPanelPage() { return <Placeholder title="Expert Panel" issue={3} icon="expert" variant="text" /> }

function WorkspaceRoutes() {
  const { apiKey } = useApi()
  return <Routes><Route element={<DataScope key={apiKey}><Shell /></DataScope>}>
    <Route index element={<DashboardPage />} />
    <Route path="spaces" element={<SpaceListPage />} />
    <Route path="spaces/:id" element={<SpaceDetailPage />} />
    <Route path="spaces/:id/expert" element={<ExpertPanelPage />} />
    <Route path="expert" element={<ExpertPanelPage />} />
    <Route path="settings" element={<SettingsPage />} />
    <Route path="onboarding" element={<OnboardingPage />} />
    <Route path="*" element={<section className="message"><h1>Page not found</h1><Link to="/">Back to dashboard</Link></section>} />
  </Route></Routes>
}
export default function App() {
  return <ErrorBoundary><ApiProvider><BrowserRouter basename={import.meta.env.BASE_URL}>
    <WorkspaceRoutes />
  </BrowserRouter></ApiProvider></ErrorBoundary>
}
