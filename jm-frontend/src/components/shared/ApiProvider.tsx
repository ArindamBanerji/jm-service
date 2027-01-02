import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'

import { Link, useNavigate } from 'react-router-dom'

import { fingerprint, saveRecord } from '../../pages/keyRecords'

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
  constructor(readonly status: number, readonly detail?: string, friendly = 'Data temporarily unavailable. Please try again.') {
    super(friendly)
  }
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
    }).catch(error => {
      if (init?.signal?.aborted) throw error
      throw new ApiError(0)
    })
    if (!response.ok) {
      let detail: string | undefined
      let friendly: string | undefined
      if (response.headers.get('content-type')?.includes('json')) {
        const body = await response.json().catch(() => null)
        if (typeof body?.detail === 'string') detail = body.detail
        const denial = typeof body?.detail === 'object' && body.detail ? body.detail : body
        if (denial?.error === 'rate_limited') {
          const retry = Number(response.headers.get('Retry-After'))
          friendly = retry > 0 ? 'Request limit reached. Try again in ' + retry + ' seconds.' : 'Request limit reached. Please try again shortly.'
        } else if (denial?.upgrade_url && (response.status === 403 || response.status === 429)) {
          const feature = String(denial.feature || 'This allowance').replaceAll('_', ' ')
          setPricing(denial.required_tier ? feature + ' requires ' + denial.required_tier : 'Monthly decision limit reached')
        }
      }
      throw new ApiError(response.status, detail, friendly)
    }
    if (headers.get('Accept') === 'text/csv') {
      if (!response.headers.get('Content-Type')?.startsWith('text/csv')) throw new ApiError(response.status)
      return await response.text() as T
    }
    return response.status === 204 ? undefined as T : response.json().catch(() => { throw new ApiError(response.status) })
  }, [apiKey])
  async function checkout(tier: 'starter' | 'pro' | 'business') {
    setBusy(true)
    setBillingMessage('')
    try {
      const data = await request<{checkout_url: string | null; message?: string; transaction_id?: string;
        client_side_token?: string}>('billing/checkout', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({tier}),
      })
      if (data.transaction_id && data.client_side_token) {
        try {
          const { initializePaddle } = await import('@paddle/paddle-js')
          const paddle = await initializePaddle({token: data.client_side_token,
            environment: data.client_side_token.startsWith('test_') ? 'sandbox' : 'production'})
          if (paddle) {
            paddle.Checkout.open({transactionId: data.transaction_id, settings: {displayMode:'overlay'}})
            dialog.current?.close()
            return
          }
        } catch {
          // The hosted checkout can still open when an extension blocks the SDK.
        }
      }
      if (data.checkout_url && new URL(data.checkout_url).protocol === 'https:') location.assign(data.checkout_url)
      else setBillingMessage(data.message || 'Contact sales')
    } catch (e) { setBillingMessage(e instanceof ApiError ? e.message : 'Checkout unavailable. Please retry.') }
    finally { setBusy(false) }
  }
  return <Context.Provider value={{ baseUrl, apiKey, setApiKey, request }}>{children}
    {pricing && <dialog ref={dialog} onClose={closePricing} aria-labelledby="billing-title" className="plan-dialog">
      <h2 id="billing-title">{pricing}</h2>
      <PlanCatalog />
      <div className="button-row">{(['starter','pro','business'] as const).map(tier =>
        <button key={tier} disabled={busy || !apiKey} onClick={() => void checkout(tier)}>Choose {tier}</button>)}
        <button onClick={() => dialog.current?.close()}>Close</button></div>
      <p role="status">{billingMessage}</p>{billingMessage === 'Contact sales' && <a href="mailto:banerji.arindam@gmail.com">Email sales</a>}
    </dialog>}
  </Context.Provider>
}

export function useApi() {
  const api = useContext(Context)
  if (!api) throw new Error('An ApiProvider is required')
  return api
}

type PublicPlan = {
  id: string; name: string; price: string; decisions_per_month: number | null
  spaces: number | null; features: string[]
}

function PlanCatalog() {
  const [plans, setPlans] = useState<PublicPlan[]>([])
  const [failed, setFailed] = useState(false)
  const [attempt, retry] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    setFailed(false)
    async function load() {
      const url = new URL('/jm/pricing/api', new URL(baseUrl, location.origin))
      const response = await fetch(url, {signal: controller.signal})
      if (!response.ok) throw Error('Pricing unavailable')
      const { tiers } = await response.json()
      if (!Array.isArray(tiers) || !tiers.length) throw Error('Missing plans')
      if (!controller.signal.aborted) setPlans(tiers)
    }
    load().catch(() => { if (!controller.signal.aborted) setFailed(true) })
    return () => controller.abort()
  }, [attempt])
  if (failed) return <p role="alert">Plan details are unavailable. <button className="retry-button" onClick={() => retry(n => n + 1)}>Retry</button></p>
  if (!plans.length) return <p>Loading plans…</p>
  return <dl>{plans.map(plan => <div key={plan.id}>
    <dt>{plan.name} · {plan.price}</dt>
    <dd>{plan.decisions_per_month?.toLocaleString() ?? 'Unlimited'} decisions/month · {plan.spaces ?? 'Unlimited'} {plan.spaces === 1 ? 'space' : 'spaces'}.
      {' '}{plan.features.join(', ')}.</dd>
  </div>)}</dl>
}

export function KeyPrompt() {
  const { setApiKey } = useApi()
  const [value, setValue] = useState('')
  const demoHost = 'https://abanerji-rgi-demo.static.hf.space'
  const [demoUrl, setDemoUrl] = useState(demoHost + '/expert.html')
  useEffect(() => {
    const controller = new AbortController()
    const url = demoHost + '/brain_demo.html'
    fetch(url, {method: 'HEAD', signal: controller.signal, credentials: 'omit', referrerPolicy: 'no-referrer'})
      .then(response => { if (response.ok && !controller.signal.aborted) setDemoUrl(url) })
      .catch(() => { /* Keep the published expert demo when the preferred page is unavailable. */ })
    return () => controller.abort()
  }, [])
  return <section className="welcome">
    <header className="welcome-hero"><h1>Enterprise Brain</h1>
      <p className="tagline">Turn accumulated expertise into a persistent, programmable software asset.</p>
    </header>
    <div className="connect-options">
      <form className="option key-form" onSubmit={e => { e.preventDefault(); setApiKey(value) }}>
        <h2>Already have a key?</h2>
        <label htmlFor="tenant-key">Tenant API key</label>
        <input id="tenant-key" type="password" autoComplete="off" value={value}
          onChange={e => setValue(e.target.value)} required />
        <button className="action" disabled={!value.trim()}>Connect</button>
        <Link to="/recover">Lost your key?</Link>
      </form>
      <section className="option"><h2>New to Enterprise Brain?</h2>
        <ul>
          <li><a href="/jm/brain/#onboarding">Register for a free account →</a></li>
          <li><a href={demoUrl}>Try the interactive demo →</a></li>
          <li><a href="/docs/quickstart">Read the quickstart →</a></li>
        </ul>
        <p className="fine">Free tier: 10,000 decisions/month. No credit card.</p>
      </section>
    </div>
  </section>
}

export function RegistrationForm() {
  const navigate = useNavigate()
  const { baseUrl, setApiKey } = useApi()
  const [email, setEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function register() {
    setBusy(true)
    setError('')
    try {
      const endpoint = new URL(baseUrl + '/../register', location.origin)
      const response = await fetch(endpoint, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ email: email.trim() }), redirect: 'error',
      })
      if (response.status === 409) throw Error('This email already has a workspace. Connect with your tenant API key.')
      if (response.status === 429) throw Error('Too many registration attempts. Please try again later.')
      if (!response.ok) throw Error('Registration is unavailable. Please try again.')
      const data = await response.json()
      if (typeof data.api_key !== 'string' || !data.api_key.trim()) throw Error('The registration response is missing your key.')
      if (typeof data.tenant_id === 'string') {
        const issued = new Date().toISOString()
        const key: string = data.api_key
        void fingerprint(key).then(tag => saveRecord(data.tenant_id, {
          fingerprint: tag, label: 'Workspace key', suffix: key.slice(-4), created: issued,
        })).catch(() => { /* Registration can continue without local metadata. */ })
      }
      navigate('/onboarding', {replace: true, state: {registered: true}})
      setApiKey(data.api_key)
    } catch (e) {
      setError(e instanceof Error && !(e instanceof TypeError || e instanceof SyntaxError) ? e.message : 'Registration temporarily unavailable. Please try again.')
    } finally { setBusy(false) }
  }
  return <section className="welcome signup">
    <header className="welcome-hero"><h1>Judgment Evals</h1>
      <p className="tagline">Score decisions, verify outcomes, and see how your evaluator learns.</p>
      <p className="free-plan"><strong>10,000 decisions/month.</strong> One decision space.<br />
        Under 15ms per decision. Free forever.</p></header>
    <form className="option key-form" onSubmit={e => { e.preventDefault(); if (!busy) void register() }}>
      <h2>Create your workspace</h2>
      <label htmlFor="signup-email">Email address</label>
      <input id="signup-email" type="email" autoComplete="email" required value={email} onChange={e => setEmail(e.target.value)} />
      <button className="action" disabled={busy}>{busy ? 'Creating workspace…' : 'Create free account'}</button>
      {error && <p role="alert">{error}</p>}
      <div className="signup-links"><Link to="/">Already have a key?</Link>
        <Link to="/recover" state={{email}}>Lost your key?</Link></div>
    </form>
  </section>
}
