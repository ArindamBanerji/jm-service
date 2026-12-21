import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'

const keySlot = 'jm.brain.apiKey'
const baseUrl = (import.meta.env.VITE_API_BASE || '/jm/v1').replace(/\/$/, '')

export function readPreference(slot: string) {
  try { return localStorage.getItem(slot) } catch { return null }
}

export function writePreference(slot: string, value: string) {
  try {
    if (value) localStorage.setItem(slot, value)
    else localStorage.removeItem(slot)
  } catch { /* The current tab can still use its in-memory preference. */ }
}

function initialKey() {
  const url = new URL(window.location.href)
  const key = url.searchParams.get('key')?.trim()
  if (url.searchParams.has('key')) {
    url.searchParams.delete('key')
    history.replaceState(history.state, '', url)
  }
  if (key) writePreference(keySlot, key)
  return key || readPreference(keySlot) || ''
}

type Api = {
  baseUrl: string
  apiKey: string
  setApiKey: (value: string) => void
  request: <T>(path: string, init?: RequestInit) => Promise<T>
}
export class ApiError extends Error {
  constructor(readonly status: number, readonly detail?: string) { super('Request failed (' + status + ')') }
}

const Context = createContext<Api | null>(null)
export function ApiProvider({ children }: { children: ReactNode }) {
  const [apiKey, setKey] = useState(initialKey)
  const setApiKey = (value: string) => {
    const key = value.trim()
    writePreference(keySlot, key)
    setKey(key)
  }
  const request = useCallback(async <T,>(path: string, init?: RequestInit): Promise<T> => {
    const headers = new Headers(init?.headers)
    headers.set('X-API-Key', apiKey)
    const response = await fetch(baseUrl + '/' + path.replace(/^\/+/, ''), {
      ...init, headers, redirect: 'error',
    })
    if (!response.ok) {
      let detail: string | undefined
      if (response.headers.get('content-type')?.includes('json')) {
        const body = await response.json().catch(() => null)
        if (typeof body?.detail === 'string') detail = body.detail
      }
      throw new ApiError(response.status, detail)
    }
    return response.status === 204 ? undefined as T : response.json()
  }, [apiKey])
  return <Context.Provider value={{ baseUrl, apiKey, setApiKey, request }}>{children}</Context.Provider>
}

export function useApi() {
  const api = useContext(Context)
  if (!api) throw new Error('An ApiProvider is required')
  return api
}

export function KeyPrompt() {
  const { setApiKey } = useApi()
  const [value, setValue] = useState('')
  return <form className="message key-form" onSubmit={e => { e.preventDefault(); setApiKey(value) }}>
    <h1>Connect your workspace</h1>
    <label htmlFor="tenant-key">Tenant API key</label>
    <input id="tenant-key" type="password" autoComplete="off" value={value}
      onChange={e => setValue(e.target.value)} required />
    <button className="action" disabled={!value.trim()}>Connect</button>
  </form>
}
