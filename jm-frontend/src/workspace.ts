import { useEffect, useState } from 'react'
import { useApi } from './components/shared/ApiProvider'

export type Space = { id: string; config: { name: string } }
type SpacePage = { items: Space[]; next_cursor: string | null }
type Usage = { tenant_id: string; tenant_name?: string; scored: number; quota: number | null }
type CohortAlert = { agent_id: string; alert_type: string; category: string | null; detected_at: string }
export type Notice = CohortAlert & { space: Space }

export function useWorkspace() {
  const { apiKey, request } = useApi()
  const [spaces, setSpaces] = useState<Space[] | null>(null)
  const [usage, setUsage] = useState<Usage | null>(null)
  const [error, setError] = useState<Error | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (!apiKey) return
    const controller = new AbortController()
    const { signal } = controller
    setError(null)
    request<Usage>('usage', { signal }).then(data => {
      if (!signal.aborted) setUsage(data)
    }).catch(() => { /* Navigation remains available if usage is unavailable. */ })
    async function load() {
      const all: Space[] = []
      let cursor: string | null = null
      do {
        const query: string = cursor ? '?cursor=' + encodeURIComponent(cursor) : ''
        const page: SpacePage = await request('spaces' + query, { signal })
        all.push(...page.items)
        cursor = page.next_cursor
      } while (cursor)
      if (!signal.aborted) setSpaces(all)
    }
    load().catch(e => { if (!signal.aborted) setError(e) })
    return () => controller.abort()
  }, [apiKey, request, attempt])
  return { spaces, setSpaces, usage, error, retry: () => setAttempt(a => a + 1) }
}

export function useAlerts(spaces: Space[] | null) {
  const { request } = useApi()
  const [alerts, setAlerts] = useState<Notice[] | null>(null)
  useEffect(() => {
    if (!spaces?.length) return
    const controller = new AbortController()
    const { signal } = controller
    async function load(all: Space[]) {
      const notices: Notice[] = []
      // Bound concurrent reads for tenants with many spaces.
      for (let i = 0; i < all.length; i += 4) {
        await Promise.all(all.slice(i, i + 4).map(async space => {
          const result = await request<{ alerts: CohortAlert[] }>(
            'spaces/' + encodeURIComponent(space.id) + '/cohorts/alerts', { signal })
          notices.push(...result.alerts.map(item => ({ ...item, space })))
        }))
      }
      if (!signal.aborted) setAlerts(notices.sort((a, b) => Date.parse(b.detected_at) - Date.parse(a.detected_at)))
    }
    load(spaces).catch(() => { if (!signal.aborted) setAlerts(null) })
    return () => controller.abort()
  }, [spaces, request])
  return alerts
}
