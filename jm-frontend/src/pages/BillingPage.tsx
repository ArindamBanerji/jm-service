import { useEffect, useRef, useState } from 'react'
import { useApi } from '../components/shared/ApiProvider'
import { Failure, Panel } from './panels'
import { ErrorBoundary } from '../components/shared/ErrorBoundary'
import { LoadingSkeleton } from '../components/shared/LoadingSkeleton'
import { ApiError } from '../components/shared/ApiProvider'
import { useRead, useReader } from './data'

type Metric = 'decisions' | 'spaces' | 'entities'
type Invoice = {date: string; amount: number; currency: string; status: string; paddle_invoice_url: string | null}
type Billing = {
  current_plan: string; monthly_price: number | null; currency: string
  billing_period_start: string | null; billing_period_end: string | null; next_billing_date: string | null
  usage_this_period: Record<Metric, number>; limits: Record<Metric, number | null>
  effective_until: string | null; can_cancel: boolean; invoices: Invoice[]; message: string | null
}
const metrics: Metric[] = ['decisions', 'spaces', 'entities']
const day = (value: string) => new Intl.DateTimeFormat(undefined, {dateStyle: 'medium', timeZone: 'UTC'}).format(new Date(value))
const money = (currency: string) => new Intl.NumberFormat(undefined, {style: 'currency', currency})

// The reader belongs to the authenticated workspace and is replaced on key changes.
const lastBilling = new WeakMap<ReturnType<typeof useReader>, Billing>()

export function BillingPage() {
  const { request } = useApi()
  const reader = useReader()
  const { data: fresh, error, retry } = useRead<Billing>('account/billing')
  const denied = error instanceof ApiError && [401, 403].includes(error.status)
  useEffect(() => {
    if (denied) lastBilling.delete(reader)
    else if (fresh) lastBilling.set(reader, fresh)
  }, [reader, fresh, denied])
  const data = fresh ?? (!denied ? lastBilling.get(reader) : undefined)
  const dialog = useRef<HTMLDialogElement>(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [cancelDate, setCancelDate] = useState<string | null>(null)
  useEffect(() => { setCancelDate(null) }, [data])
  async function cancel() {
    if (busy) return
    setBusy(true)
    setNotice('')
    try {
      const response = await request<{effective_until: string}>('account/cancel', {method: 'POST'})
      setCancelDate(response.effective_until)
      dialog.current?.close()
      retry()
    } catch {
      setNotice('Cancellation could not be confirmed. Please retry.')
    } finally {
      setBusy(false)
    }
  }
  const until = cancelDate ?? data?.effective_until
  return <div className="adm-page"><header><h1>Billing</h1></header>
    {error && <Failure text="Billing data temporarily unavailable" retry={retry}/>}
    {data && !fresh && <p role="status">Showing previously loaded billing data.</p>}
    {!data ? <Panel title="Current plan"><div aria-label="Billing details pending">
      <LoadingSkeleton variant="text"/><progress aria-label="Usage pending" value={0} max={1}/>
      <p>Billing period · {error ? 'Unavailable' : 'Loading…'}</p>
      <p>Next billing date · {error ? 'Unavailable' : 'Loading…'}</p>
    </div></Panel> : <>
      <ErrorBoundary>{() => <Panel title="Current plan">
        <strong className="adm-plan">{data.current_plan}</strong>
        <p>{data.monthly_price == null ? 'Subscription-specific pricing' : money(data.currency).format(data.monthly_price) + ' / month'}</p>
        <p>Billing period · {data.billing_period_start && data.billing_period_end
          ? day(data.billing_period_start) + ' – ' + day(data.billing_period_end) : 'Unavailable'}</p>
        <p>Next billing date · {until || !data.next_billing_date ? '—' : day(data.next_billing_date)}</p>
        {until && <p role="status" className="pill warning">Cancelled — access until {day(until)}</p>}
        <div className="button-row"><a className="action" href="#pricing">Change plan</a>
          {fresh && data.can_cancel && !until && <button className="quiet" onClick={() => {setNotice(''); dialog.current?.showModal()}}>Cancel subscription</button>}
        </div>
      </Panel>}</ErrorBoundary>
      <ErrorBoundary>{() => <Panel title="Usage"><dl>{metrics.map(metric => {
        const used = data.usage_this_period[metric], cap = data.limits[metric]
        return <div key={metric}><dt className="adm-plan">{metric}</dt>
          <dd>{used.toLocaleString()} / {cap == null ? 'Unlimited' : cap.toLocaleString()}
            {cap != null && <progress aria-label={metric} value={Math.min(used, cap)} max={Math.max(1,cap)}/>}
          </dd></div>
      })}</dl></Panel>}</ErrorBoundary>
      <ErrorBoundary>{() => <Panel title="Invoice history">{!data.invoices.length ? <p>{data.message ?? 'No invoices in the last 12 months.'}</p> :
        <div style={{maxWidth:'100%',overflowX:'auto'}}><table><thead><tr>
          {['Date','Amount','Status','Invoice'].map(label=><th key={label}>{label}</th>)}
        </tr></thead><tbody>{data.invoices.map((invoice,i) => {
          const fmt = money(invoice.currency)
          const digits = fmt.resolvedOptions().maximumFractionDigits ?? 2
          return <tr key={i}><td>{day(invoice.date)}</td><td>{fmt.format(invoice.amount / 10 ** digits)}</td>
            <td>{invoice.status}</td><td>{invoice.paddle_invoice_url?.startsWith('https://') &&
              <a href={invoice.paddle_invoice_url} target="_blank" rel="noopener noreferrer">View invoice</a>}</td></tr>
        })}</tbody></table></div>}
      </Panel>}</ErrorBoundary>
    </>}
    <dialog className="adm-dialog" ref={dialog} aria-labelledby="cancel-title" onCancel={e=>{if(busy)e.preventDefault()}}>
      <h2 id="cancel-title">Cancel subscription?</h2><p>Your current plan stays active until the end of the billing period.</p>
      {notice && <p role="alert">{notice}</p>}
      <div className="button-row"><button autoFocus disabled={busy} onClick={()=>dialog.current?.close()}>Keep subscription</button>
        <button disabled={busy} onClick={cancel}>Confirm cancellation</button></div>
    </dialog></div>
}
