import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'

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
  const [pricing, setPricing] = useState<string | null>(() => location.hash === '#pricing' ? 'Compare plans' : null)
  const [billingMessage, setBillingMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const show = () => { if (location.hash === '#pricing') { setBillingMessage(''); setPricing('Compare plans') } }
    window.addEventListener('hashchange', show)
    return () => window.removeEventListener('hashchange', show)
  }, [])
  useEffect(() => { if (pricing && !dialog.current?.open) dialog.current?.showModal() }, [pricing])
  function closePricing() {
    setPricing(null)
    setBillingMessage('')
    if (location.hash === '#pricing') history.replaceState(history.state, '', location.pathname + location.search)
  }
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
        const denial = typeof body?.detail === 'object' && body.detail ? body.detail : body
        if (denial?.upgrade_url && (response.status === 403 || response.status === 429)) {
          const feature = String(denial.feature || 'This allowance').replaceAll('_', ' ')
          setPricing(denial.required_tier ? feature + ' requires ' + denial.required_tier : 'Monthly decision limit reached')
        }
      }
      throw new ApiError(response.status, detail)
    }
    return response.status === 204 ? undefined as T : response.json()
  }, [apiKey])
  async function checkout(tier: 'starter' | 'pro') {
    setBusy(true)
    setBillingMessage('')
    try {
      const data = await request<{checkout_url: string | null; message?: string}>('billing/checkout', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({tier}),
      })
      if (data.checkout_url && new URL(data.checkout_url).protocol === 'https:') location.assign(data.checkout_url)
      else setBillingMessage(data.message || 'Contact sales')
    } catch (e) { setBillingMessage(e instanceof ApiError && e.detail ? e.detail : 'Checkout unavailable. Please retry.') }
    finally { setBusy(false) }
  }
  return <Context.Provider value={{ baseUrl, apiKey, setApiKey, request }}>{children}
    {pricing && <dialog ref={dialog} onClose={closePricing} aria-labelledby="billing-title" className="plan-dialog">
      <h2 id="billing-title">{pricing}</h2>
      <dl><dt>Starter</dt><dd>100,000 decisions, 10 spaces, entity memory and CSV export.</dd>
      <dt>Pro</dt><dd>500,000 decisions, 25 spaces, drift detection, transfer and JSON export.</dd></dl>
      <div className="button-row">{(['starter','pro'] as const).map(tier =>
        <button key={tier} disabled={busy} onClick={() => void checkout(tier)}>Choose {tier}</button>)}
        <button onClick={() => dialog.current?.close()}>Close</button></div>
      <p role="status">{billingMessage}</p>{billingMessage === 'Contact sales' && <a href="mailto:hello@judgmentmemory.com">Email sales</a>}
    </dialog>}
  </Context.Provider>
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
