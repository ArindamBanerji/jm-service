import { useEffect, useState } from 'react'
import { ApiError, useApi } from './components/shared/ApiProvider'

export type Space = { id: string; created_at?: string; config: {
  name: string; categories?: string[]; factors?: string[]; actions?: string[];
  effective_from?: string | null; effective_until?: string | null
} }
type SpacePage = { items: Space[]; next_cursor: string | null }
type Allowance = { tier?: string; decisions_this_month?: number; decisions_limit?: number | null; usage_pct?: number }
export type Usage = Allowance & { plan?: string; tenant_id: string; tenant_name?: string; scored: number; quota: number | null }
export function normalizeUsage<T extends Allowance & { plan?: string; scored: number; quota: number | null }>(value: T): T {
  return { ...value, plan: value.tier ?? value.plan, scored: value.decisions_this_month ?? value.scored,
    quota: value.decisions_limit === undefined ? value.quota : value.decisions_limit }
}

export type CohortAlert = { delta: number; agent_id: string; alert_type: string; category: string | null; detected_at: string }
export type Notice = CohortAlert & { space: Space }

export function useWorkspace() {
  const { apiKey, request } = useApi()
  const [spaces, setSpaces] = useState<Space[] | null>(null)
  const [usage, setUsage] = useState<Usage | null>(null)
  const [usageError, setUsageError] = useState(false)
  const [error, setError] = useState<Error | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (!apiKey) return
    const controller = new AbortController()
    const { signal } = controller
    setError(null)
    setUsageError(false)
    request<Usage>('usage', { signal }).then(data => {
      if (!signal.aborted) setUsage(normalizeUsage(data))
    }).catch(() => { if (!signal.aborted) setUsageError(true) })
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
    load().catch(error => {
      if (signal.aborted) return
      if (error instanceof ApiError && [401, 403].includes(error.status)) {
        setSpaces(null)
        setUsage(null)
      }
      setError(error)
    })
    return () => controller.abort()
  }, [apiKey, request, attempt])
  return { spaces, setSpaces, usage, usageError, error, retry: () => setAttempt(a => a + 1) }
}
