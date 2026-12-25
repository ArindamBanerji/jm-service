import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { visit, workspace } from './workspace-fixture'

const paid = {
  current_plan:'pro', monthly_price:149, currency:'USD', billing_period_start:'2026-12-01',
  billing_period_end:'2027-01-01', next_billing_date:'2027-01-01', effective_until:null as string | null,
  can_cancel:true, usage_this_period:{decisions:2400, spaces:2, entities:10},
  limits:{decisions:200000,spaces:15,entities:100}, invoices:[], message:null,
}
async function setup(page: Page, changes = {}, spaceCount = 1) {
  await workspace(page, {count:spaceCount})
  let data = {...paid, ...changes}
  await page.route('**/v1/account/billing', route=>route.fulfill({json:data,
    headers:{'X-RateLimit-Limit':'1000','X-RateLimit-Remaining':'999','X-RateLimit-Reset':'1798761600'}}))
  await page.route('**/v1/account/cancel', route=>{
    expect(route.request().method()).toBe('POST')
    data = {...data, effective_until:'2027-01-01'}
    return route.fulfill({json:{effective_until:'2027-01-01'}})
  })
}

test('failed billing refresh keeps the last plan until retry succeeds', async ({page}) => {
  await setup(page)
  await visit(page, './billing')
  await expect(page.getByLabel('Current plan')).toContainText('$149.00')
  await page.route('**/v1/account/billing', route => route.fulfill({status:503,json:{detail:'internal exception'}}), {times:1})
  await page.getByRole('button',{name:'Cancel subscription'}).click()
  await page.getByRole('button',{name:'Confirm cancellation'}).click()
  await expect(page.getByText('Showing previously loaded billing data.')).toBeVisible()
  await expect(page.getByLabel('Current plan')).toContainText('$149.00')
  await page.getByRole('button',{name:'Retry'}).click()
  await expect(page.getByText('Showing previously loaded billing data.')).toHaveCount(0)
})

test('billing opens from the sidebar', async ({page})=>{
  await setup(page)
  await visit(page)
  await page.getByRole('link',{name:'Billing',exact:true}).click()
  await expect(page.getByRole('heading',{name:'Current plan'})).toBeVisible()
})

test('current plan includes monthly price and renewal', async ({page})=>{
  await setup(page); await visit(page,'./billing')
  const plan = page.getByRole('region',{name:'Current plan'})
  await expect(plan).toContainText('pro')
  await expect(plan).toContainText('$149.00')
  await expect(plan).toContainText('Next billing date')
})

for (const metric of ['decisions','spaces','entities'] as const) {
  test('usage displays '+metric, async({page})=>{
    await setup(page); await visit(page,'./billing')
    await expect(page.getByRole('progressbar',{name:metric})).toHaveAttribute('value',String(paid.usage_this_period[metric]))
  })
}

test('unavailable billing history', async ({page})=>{
  await setup(page,{message:'Billing history unavailable'}); await visit(page,'./billing')
  await expect(page.getByText('Billing history unavailable')).toBeVisible()
})
test('empty history is distinct from provider errors', async ({page})=>{
  await setup(page); await visit(page,'./billing')
  await expect(page.getByText('No invoices in the last 12 months.')).toBeVisible()
})
test('invoice uses provider URL and minor units', async ({page})=>{
  await setup(page,{invoices:[{date:'2026-12-01',amount:14900,currency:'USD',status:'completed',
    paddle_invoice_url:'https://example.test/signed-invoice'}]}); await visit(page,'./billing')
  await expect(page.getByRole('table')).toContainText('$149.00')
  await expect(page.getByRole('link',{name:'View invoice'})).toHaveAttribute('href','https://example.test/signed-invoice')
})
test('confirm cancellation displays the access date', async ({page})=>{
  await setup(page); await visit(page,'./billing')
  await page.getByRole('button',{name:'Cancel subscription'}).click()
  await page.getByRole('button',{name:'Keep subscription'}).click()
  await page.getByRole('button',{name:'Cancel subscription'}).click()
  await page.getByRole('button',{name:'Confirm cancellation'}).click()
  await expect(page.getByText(/Cancelled — access until/)).toBeVisible()
  await expect(page.getByRole('button',{name:'Cancel subscription'})).toHaveCount(0)
})
test('change plan opens existing checkout dialog', async ({page})=>{
  await setup(page); await visit(page,'./billing')
  await page.getByRole('link',{name:'Change plan'}).click()
  await expect(page.getByRole('button',{name:'Choose starter'})).toBeVisible()
})
test('empty workspace can access billing', async({page})=>{
  await setup(page,{},0); await visit(page,'./billing')
  await expect(page.getByRole('heading',{name:'Billing',exact:true})).toBeVisible()
})
test('checkout overlay receives the server-issued transaction', async ({page})=>{
  await setup(page)
  await page.addInitScript(() => {
    Object.assign(window, {PaddleBillingV1: {
      Environment: {set: () => {}}, Initialize: () => {},
      Checkout: {open: (options: {transactionId:string; settings:{displayMode:string}}) => {
        document.body.dataset.checkout = options.transactionId + '/' + options.settings.displayMode
      }}
    }})
  })
  await page.route('**/v1/billing/checkout', route=>route.fulfill({json:{
    transaction_id:'txn_example', client_side_token:'test_example',
    checkout_url:'https://example.test/hosted-checkout'
  }}))
  await visit(page,'./billing')
  await page.getByRole('link',{name:'Change plan'}).click()
  await page.getByRole('button',{name:'Choose starter'}).click()
  await expect(page.locator('body')).toHaveAttribute('data-checkout','txn_example/overlay')
  await expect(page.getByRole('dialog')).toHaveCount(0)
})
test('mobile billing fits the viewport', async ({page})=>{
  await page.setViewportSize({width:375,height:812})
  await setup(page); await visit(page,'./billing')
  await expect(page.getByRole('heading',{name:'Invoice history'})).toBeVisible()
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(375)
})
