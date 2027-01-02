import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { useOutletContext } from 'react-router-dom'
import { ApiError, useApi } from '../components/shared/ApiProvider'
import type { Space, Usage, CohortAlert } from '../workspace'

export const spacePath = (id: string) => 'spaces/' + encodeURIComponent(id)
export const detailPath = (id: string) => '/' + spacePath(id)
export const chainRedesignMessage = 'Chain transfer is being redesigned based on validation results. Existing chains and history remain visible.'
export type Workspace = { spaces: Space[]; usage: Usage | null; usageError: boolean; retry: () => void }
export const useTenant = () => useOutletContext<Workspace>()
type Entry = { result: Promise<unknown>; expires: number }
function makeReader(request: ReturnType<typeof useApi>['request']) {
  const cache = new Map<string, Entry>()
  const controller = new AbortController()
  const queue: Array<() => void> = []
  let active = 0
  async function execute(path: string) {
    if (active >= 4) await new Promise<void>((resolve) => queue.push(resolve))
    active++
    try {
      controller.signal.throwIfAborted()
      return await request(path, { signal: controller.signal })
    } finally {
      active--
      queue.shift()?.()
    }
  }
  return {
    read<T>(path: string): Promise<T> {
      const hit = cache.get(path)
      if (hit && hit.expires > Date.now()) return hit.result as Promise<T>
      for (const [key, value] of cache) if (value.expires < Date.now()) cache.delete(key)
      const entry = { result: execute(path), expires: Infinity }
      cache.set(path, entry)
      entry.result.then(
        () => {
          entry.expires = Date.now() + 30_000
        },
        () => {
          if (cache.get(path) === entry) cache.delete(path)
        }
      )
      return entry.result as Promise<T>
    },
    invalidate: (path: string) => cache.delete(path),
    dispose: () => {
      controller.abort()
      cache.clear()
    },
  }
}
const Reader = createContext<ReturnType<typeof makeReader> | null>(null)
export function DataScope({ children }: { children: ReactNode }) {
  const { request } = useApi()
  const reader = useMemo(() => makeReader(request), [request])
  useEffect(() => () => reader.dispose(), [reader])
  return <Reader.Provider value={reader}>{children}</Reader.Provider>
}
export function useReader() {
  const reader = useContext(Reader)
  if (!reader) throw Error('Missing workspace data provider')
  return reader
}
export type Result<T> = { data: T; error?: never } | { data?: never; error: Error }
export function useReads<T>(paths: string[]) {
  const reader = useReader()
  const key = JSON.stringify(paths)
  const list = useMemo<string[]>(() => JSON.parse(key), [key])
  const [attempt, setAttempt] = useState(0)
  const [state, setState] = useState<{ key: string; rows: Result<T>[] }>()
  useEffect(() => {
    let current = true
    Promise.all(
      list.map(async (path) => {
        try {
          return { data: await reader.read<T>(path) }
        } catch (error) {
          return { error: error instanceof Error ? error : Error('Request failed') }
        }
      })
    ).then((rows) => {
      if (current) setState({ key, rows })
    })
    return () => {
      current = false
    }
  }, [reader, list, key, attempt])
  const retry = useCallback(() => {
    list.forEach(reader.invalidate)
    setAttempt((i) => i + 1)
  }, [list, reader])
  const rows = state?.key === key ? state.rows : []
  return { rows, retry, loading: !!paths.length && rows.length === 0 }
}
export function useRead<T>(path: string | null) {
  const { rows, loading, retry } = useReads<T>(path ? [path] : [])
  return { data: rows[0]?.data, error: rows[0]?.error, loading, retry }
}
export function useSpaceAlerts(spaces: Space[]) {
  const result = useReads<{ alerts: CohortAlert[] }>(
    spaces.map((s) => spacePath(s.id) + '/cohorts/alerts')
  )
  const alerts = result.rows
    .flatMap((r, i) => (r.data?.alerts ?? []).map((a) => ({ ...a, space: spaces[i] })))
    .sort((a, b) => Date.parse(b.detected_at) - Date.parse(a.detected_at))
  return {
    ...result,
    alerts,
    available: result.rows.some((r) => !!r.data),
    failed: result.rows.some((r) => r.error && !missing(r.error)),
  }
}
export const missing = (error?: Error) => error instanceof ApiError && error.status === 404
export type Gate = {
  category: string
  status: 'OPEN' | 'CLOSED'
  verified: number
  q: number | null
  alpha: number
  signal: number
  theta: number | null
}
export type Gates = { categories: Gate[] }
export type Overview = {
  total_decisions: number
  verified: number
  accuracy: number | null
  trend_7d?: number | null
}
export type Point = {
  timestamp: string
  category: string
  running_accuracy: number | null
  accuracy?: number | null
  verified?: boolean | number
  verified_count?: number
  gate_status?: 'OPEN' | 'CLOSED'
  signal?: number | null
  theta_min: number | null
}
export type EntityMemorySnapshot = {
  entity_offset?: number
  entity_count?: number
  entity_stats?: { count?: number; mean?: number } | null
}
export type Chain = {
  chain_id: string
  source_space_id: string
  target_space_id: string
  target_name: string
  propagation_count: number
  last_propagated_at: string | null
  factor_mapping: Record<string, string>
}
export type RecordEvent = {
  event_id: string
  at: string
  kind: 'score' | 'verification'
  reference_id: string
  reference_tags?: string[]
  factors?: number[]
  data: {
    receipt_id: string
    action?: string
    category?: string
    tier?: 'SHADOW' | 'PROPOSE' | 'ADVISORY' | 'ACT'
    verdict?: string
    ranked?: { action: string; distance: number; probability: number }[]
  } & EntityMemorySnapshot
}
export type Ledger = { items: RecordEvent[]; next_cursor: string | null }
export const fmt = (n?: number | null) =>
  n == null ? '—' : n.toLocaleString(undefined, { maximumFractionDigits: 3 })
export const formatFactorName = (name: string) =>
  name.replace(/_/g, ' ').replace(/^\w/, (character) => character.toUpperCase())
export const percent = (n?: number | null) => (n == null ? '—' : Math.round(n * 100) + '%')
export const stamp = (s?: string | null) =>
  s ? new Date(s).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '—'
export const direction = (n?: number | null) =>
  n == null ? 'unknown' : n > 0 ? 'up' : n < 0 ? 'down' : 'flat'
export function alertDelta(type: string, value: number) {
  if (value == null) return '—'
  const signed = (n: number) => (n > 0 ? '+' : '') + fmt(n)
  return type === 'accuracy_drop'
    ? signed(100 * value) + ' pp'
    : type === 'stale' ? signed(value) + ' days' : (value > 0 ? '+' : '') + value.toFixed(2) + ' signal'
}
export function dateRange(s: Space) {
  const { effective_from: from, effective_until: until } = s.config
  return from || until ? (from || 'Open start') + ' → ' + (until || 'Open end') : null
}
export function useChains(spaces: Space[]) {
  const r = useReads<{ chains: Chain[] }>(spaces.map((s) => spacePath(s.id) + '/chain'))
  return {
    ...r,
    chains: r.rows.flatMap((row) => row.data?.chains ?? []),
    failed: r.rows.some((row) => row.error && !missing(row.error)),
  }
}
export function useInterval(fn: () => void, delay: number) {
  const latest = useRef(fn)
  latest.current = fn
  useEffect(() => {
    const id = window.setInterval(() => latest.current(), delay)
    return () => clearInterval(id)
  }, [delay])
}
