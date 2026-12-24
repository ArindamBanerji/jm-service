import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useApi } from '../components/shared/ApiProvider'

export function RecoveryPage() {
  const { baseUrl, setApiKey } = useApi()
  const { search, state } = useLocation()
  const navigate = useNavigate()
  const query = new URLSearchParams(search)
  const [token, setToken] = useState(() => query.get('recovery_token') || query.get('token') || '')
  const [email, setEmail] = useState(() => query.get('email') || String(state?.email ?? ''))
  const [confirming, setConfirming] = useState(Boolean(token))
  const [sent, setSent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (search) navigate('/recover', { replace: true })
  }, [navigate, search])

  async function submit() {
    setBusy(true)
    setError('')
    try {
      const response = await fetch(baseUrl + (confirming ? '/auth/recover/confirm' : '/auth/recover'), {
        method: 'POST', headers: {'Content-Type': 'application/json'}, redirect: 'error',
        body: JSON.stringify(confirming ? {email: email.trim(), token: token.trim()} : {email: email.trim()}),
      })
      if (confirming && response.status === 400) throw Error('Invalid or expired recovery token. Request a new token and try again.')
      if (response.status === 422) throw Error('Check the email address and any recovery token you entered.')
      if (response.status === 429) throw Error('Too many attempts. Please try again later.')
      if (!response.ok) throw Error('Recovery is unavailable. Please try again.')
      if (confirming) {
        const { api_key } = await response.json()
        if (typeof api_key !== 'string' || !api_key.trim()) throw Error('The recovery response is missing your new key.')
        setApiKey(api_key)
        navigate('/', { replace: true })
      } else {
        setSent(true)
        setConfirming(true)
      }
    } catch (err) {
      setError(err instanceof TypeError ? 'Could not reach the service. Check your connection and try again.' :
        err instanceof Error ? err.message : 'Recovery failed. Please try again.')
    } finally { setBusy(false) }
  }
  function switchStep() {
    setConfirming(!confirming)
    setSent(false)
    setToken('')
    setError('')
  }
  return <main className="public-entry"><section className="welcome">
    <header className="welcome-hero"><h1>Recover your workspace</h1></header>
    <form className="option key-form" onSubmit={event => {event.preventDefault(); if (!busy) void submit()}}>
      {sent && <p role="status">Recovery email sent — check your inbox.</p>}
      <label htmlFor="recover-email">Account email</label>
      <input id="recover-email" type="email" autoComplete="email" maxLength={200} required value={email}
        disabled={busy} onChange={event => setEmail(event.target.value)} />
      {confirming && <>
        <label htmlFor="recover-token">Recovery token</label>
        <input id="recover-token" type="password" autoComplete="one-time-code" maxLength={256} required
          value={token} disabled={busy} onChange={event => setToken(event.target.value)} />
        <p>Confirming replaces all active workspace keys with a new owner key. Update your integrations with the new key.</p>
      </>}
      <button className="action" disabled={busy}>{confirming ? 'Confirm recovery' : 'Send recovery email'}</button>
      {error && <p role="alert">{error}</p>}
      <button type="button" className="text-btn" disabled={busy} onClick={switchStep}>
        {confirming ? 'Request a new token' : 'I already have a recovery token'}
      </button>
      <Link to="/">Back to workspace</Link>
    </form>
  </section></main>
}
