import { BrowserRouter, Link, Route, Routes } from 'react-router-dom'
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

function DashboardPage() { return <Placeholder title="Dashboard" issue={1} icon="dashboard" variant="chart" /> }
function SpaceListPage() { return <Placeholder title="Spaces" issue={2} icon="spaces" variant="table" /> }
function SpaceDetailPage() { return <Placeholder title="Space details" issue={2} icon="spaces" variant="card" /> }
function ExpertPanelPage() { return <Placeholder title="Expert Panel" issue={3} icon="expert" variant="text" /> }
function SettingsPage() { return <Placeholder title="Settings" issue={4} icon="settings" variant="card" /> }
function OnboardingPage() { return <Placeholder title="Onboarding" issue={5} icon="brand" variant="card" /> }

function WorkspaceRoutes() {
  const { apiKey } = useApi()
  return <Routes><Route element={<Shell key={apiKey} />}>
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
