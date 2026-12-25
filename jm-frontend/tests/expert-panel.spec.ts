import { test, expect, type Page } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'
import { workspace, visit } from './workspace-fixture'

const at = '2026-12-20T12:00:00Z'
const records = Array.from({ length: 13 }, (_, i) => ({
  receipt_id: '10000000-0000-4000-8000-' + String(i + 1).padStart(12, '0'),
  reference_id: 'claim-' + (301 - i),
  category: i % 2 ? 'Standard' : 'Priority',
  action: 'Approve',
  tier: i % 2 ? 'ACT' : 'PROPOSE',
  timestamp: new Date(Date.parse(at) - i * 3600000).toISOString(),
  confidence: 0.86 - i * 0.01,
  uncertainty_score: 1 - i / 15,
  factors: { Exposure: 0.74, Completeness: 0.95, Confidence: 0.81, Recency: 0.3 },
}))
const event = (i: number) => ({
  event_id: 'e' + i,
  receipt_id: records[i].receipt_id,
  reference_id: records[i].reference_id,
  category: records[i].category,
  original_action: 'Approve',
  preferred_action: 'Review',
  created_at: '2026-12-18T12:00:00Z',
  reason: 'Supporting evidence incomplete.',
})
async function fixture(
  page: Page,
  opts: {
    empty?: boolean
    count?: number
    conflict?: 'agree' | 'correct'
    reject?: boolean
    noLabel?: boolean
    uncertaintyCases?: boolean
    belowBudget?: boolean
  } = {}
) {
  await workspace(page)
  const sample = records.slice(0, opts.count ?? 2).map((row, i) => ({
    ...row,
    uncertainty_score: opts.uncertaintyCases ? [0.29, 0.7, 0.71, 0.3, null][i] : row.uncertainty_score,
  }))
  let pending = opts.empty ? [] : sample,
    history = opts.empty ? [] : [event(12)],
    verified = 6
  const calls: { endpoint: string; body: Record<string, unknown> }[] = []
  await page.route('**/v1/spaces/s1/**', async (route) => {
    const url = new URL(route.request().url()),
      suffix = url.pathname.split('/s1/')[1]
    const json = (value: unknown, status = 200) => route.fulfill({ status, json: value })
    if (suffix === 'feedback/pending') {
      const sort = url.searchParams.get('sort')
      expect(['uncertainty', 'newest']).toContain(sort)
      const items = [...pending]
      if (sort === 'uncertainty') items.sort((a, b) => (b.uncertainty_score ?? -1) - (a.uncertainty_score ?? -1))
      const off = Number(url.searchParams.get('offset')),
        limit = Number(url.searchParams.get('limit'))
      return json({ items: items.slice(off, off + limit), has_more: items.length > off + limit,
        ...(opts.belowBudget ? { budget_warning: 'Verification rate 2.3% is below the 5% threshold for uncertainty-based gains' } : {}),
      })
    }
    if (suffix === 'feedback/history' && url.searchParams.has('mine'))
      return json({ items: history, has_more: false })
    if (suffix === 'feedback/stats' && url.searchParams.has('mine'))
      return json({
        expert: {
          submitted: history.length,
          changed: Math.min(1, history.length),
          categories_influenced: Math.min(1, history.length),
          shifts: history.length ? { Review: 0.035 } : {},
        },
      })
    if (suffix === 'gate')
      return json({
        categories: [
          {
            category: 'Standard',
            status: 'OPEN',
            verified: 36,
            q: 0.92,
            signal: 0.8,
            theta: 0.55,
            alpha: 0.9,
          },
          {
            category: 'Priority',
            status: 'CLOSED',
            verified,
            q: 0.67,
            signal: 0.24,
            theta: 0.6,
            alpha: 0.36,
          },
        ],
      })
    if (suffix === 'verify' || (suffix === 'feedback' && route.request().method() === 'POST')) {
      const body = route.request().postDataJSON()
      calls.push({ endpoint: suffix, body })
      const row = pending.find((r) => r.receipt_id === body.receipt_id)!
      if (opts.reject) return json({ detail: 'Feedback disabled' }, 403)
      if (opts.noLabel) return json({ verdict: 'NO_LABEL' })
      pending = pending.filter((r) => r !== row)
      if (opts.conflict === (suffix === 'verify' ? 'agree' : 'correct'))
        return json({ detail: 'Already reviewed' }, 409)
      if (suffix === 'verify') {
        verified++
        return json({ verdict: 'CONFIRM' })
      }
      history = [
        {
          ...event(0),
          event_id: 'fresh' + history.length,
          created_at: at,
          receipt_id: row.receipt_id,
          reference_id: row.reference_id,
          reason: body.reason,
          preferred_action: body.correct_action,
        },
        ...history,
      ]
      return json({ applied: false })
    }
    await route.fallback()
  })
  return calls
}
const open = (page: Page) => visit(page, 'spaces/s1/expert')
const queue = (page: Page) => page.getByRole('region', { name: 'Pending review queue' })
const chart = (page: Page) => page.getByRole('img', { name: 'Verified accuracy with correction events' })
async function submit(page: Page, ref = 'claim-301') {
  await queue(page).getByRole('article', { name: ref }).getByRole('button', { name: 'Correct' }).click()
  const drawer = page.getByRole('dialog')
  await drawer.getByRole('combobox', { name: 'Correct action' }).selectOption('Review')
  await drawer.getByLabel('Reason (optional)').fill('Manual evidence review.')
  await drawer.getByRole('button', { name: 'Submit correction' }).click()
}
test('queue shows recommendation, confidence and three strongest factors', async ({ page }) => {
  await fixture(page)
  await open(page)
  const card = queue(page).getByRole('article', { name: 'claim-301' })
  await expect(card).toContainText('Approve')
  await expect(card.getByLabel('Tier PROPOSE')).toBeVisible()
  await expect(card).toContainText('86%')
  await expect(card.locator('dt')).toHaveText(['Completeness', 'Confidence', 'Exposure'])
  await expect(card.getByRole('button', { name: 'Confirm Outcome' })).toBeEnabled()
})
test('pending receipts paginate ten at a time', async ({ page }) => {
  await fixture(page, { count: 13 })
  await open(page)
  await expect(queue(page).getByRole('article')).toHaveCount(10)
  await queue(page).getByRole('button', { name: 'Next' }).click()
  await expect(queue(page).getByRole('article')).toHaveCount(3)
  await expect(queue(page).getByRole('heading', { name: 'claim-291' })).toBeVisible()
  await queue(page).getByRole('button', { name: 'Previous' }).click()
  await expect(queue(page).getByRole('article')).toHaveCount(10)
})
test('drawer lists every factor and excludes original action', async ({ page }) => {
  await fixture(page)
  await open(page)
  await queue(page).getByRole('button', { name: 'Correct' }).first().click()
  const drawer = page.getByRole('dialog')
  await expect(drawer).toContainText('Recency')
  await expect(drawer.getByRole('option')).toHaveText(['Select an action', 'Review'])
  await expect(drawer.getByRole('button', { name: 'Submit correction' })).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(drawer).toBeHidden()
})
test('submit correction updates personal history and impact', async ({ page }) => {
  const calls = await fixture(page)
  await open(page)
  await submit(page)
  await expect(
    page.getByText('Correction recorded. This will improve future scoring after the gate opens.')
  ).toBeVisible()
  await expect(queue(page)).toContainText('Reviewed')
  await expect(page.getByRole('dialog')).toBeHidden()
  await expect(
    page.getByRole('region', { name: 'My corrections' }).getByRole('row', { name: /claim-301/ })
  ).toContainText('Review')
  await expect(page.getByRole('region', { name: 'Correction impact' })).toContainText('50%')
  expect(calls).toEqual([
    {
      endpoint: 'feedback',
      body: {
        receipt_id: records[0].receipt_id,
        correct_action: 'Review',
        reason: 'Manual evidence review.',
        queue_review: true,
      },
    },
  ])
})
test('confirming an observed outcome verifies the receipt and refreshes gate counts', async ({ page }) => {
  const calls = await fixture(page)
  await open(page)
  await queue(page).getByRole('button', { name: 'Confirm Outcome' }).first().click()
  await expect(queue(page)).toContainText('Reviewed')
  await expect(page.getByRole('region', { name: 'Category gates' })).toContainText('7 verified')
  expect(calls.map((c) => c.endpoint)).toEqual(['verify'])
  expect(calls[0].body).toMatchObject({
    receipt_id: records[0].receipt_id,
    executed_action: 'Approve',
    evidence_id: expect.any(String),
    observed_at: expect.any(String),
  })
})
test('more corrections add event markers to measured accuracy', async ({ page }) => {
  await fixture(page)
  await open(page)
  await expect(chart(page).locator('.correction-dot')).toHaveCount(1)
  await submit(page)
  await expect(chart(page).locator('.correction-dot')).toHaveCount(2)
  await submit(page, 'claim-300')
  await expect(chart(page).locator('.correction-dot')).toHaveCount(3)
})
test('closed gates show the remaining verification floor and open gates show active learning', async ({
  page,
}) => {
  await fixture(page)
  await open(page)
  await submit(page)
  const gates = page.getByRole('region', { name: 'Category gates' })
  await expect(gates.getByLabel('Gate OPEN')).toBeVisible()
  await expect(gates).toContainText('at least 14 more verified decisions in Priority')
  await expect(gates).toContainText('actively improving scoring in Standard')
})
for (const operation of ['agree', 'correct'] as const)
  test('409 on ' + operation + ' marks already reviewed', async ({ page }) => {
    await fixture(page, { conflict: operation })
    await open(page)
    if (operation === 'agree') await queue(page).getByRole('button', { name: 'Confirm Outcome' }).first().click()
    else await submit(page)
    await expect(queue(page)).toContainText('Already reviewed')
    await expect(page.getByRole('alert')).toHaveCount(0)
  })
test('non-final verification keeps the decision in the queue', async ({ page }) => {
  await fixture(page, { noLabel: true })
  await open(page)
  await queue(page).getByRole('button', { name: 'Confirm Outcome' }).first().click()
  await expect(page.getByText(/final outcome is still pending/)).toBeVisible()
  await expect(queue(page).getByRole('button', { name: 'Confirm Outcome' })).toHaveCount(2)
})
test('correction panels retry independently while the queue stays available', async ({page}) => {
  await fixture(page)
  await page.clock.install()
  for (const path of ['history', 'stats']) {
    await page.route('**/feedback/' + path + '?*', route => route.fulfill({status: 503, json: {detail: 'internal exception'}}), {times: 1})
  }
  await open(page)
  await expect(page.getByText('Data unavailable — retrying…')).toHaveCount(2)
  await expect(queue(page)).toContainText('claim-301')
  await page.clock.fastForward(5000)
  await expect(page.getByText('Data unavailable — retrying…')).toHaveCount(0)
  await expect(page.getByRole('region', {name:'My corrections'}).getByRole('table')).toBeVisible()
  await expect(page.getByText('Corrections submitted')).toBeVisible()
})

test('failed correction preserves draft', async ({ page }) => {
  await fixture(page, { reject: true })
  await open(page)
  await submit(page)
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText('Your key does not have permission')
  await expect(page.getByLabel('Reason (optional)')).toHaveValue('Manual evidence review.')
})
test('filter and sort saved corrections', async ({ page }) => {
  await fixture(page)
  await open(page)
  await submit(page)
  const h = page.getByRole('region', { name: 'My corrections' })
  await h.getByLabel('From (UTC)').fill('2026-12-20')
  await expect(h.locator('tbody tr')).toHaveCount(1)
  await h.getByRole('combobox').selectOption('Approve')
  await expect(h).toContainText('No matching corrections')
  await h.getByRole('combobox').selectOption('')
  await h.getByLabel('From (UTC)').fill('')
  await h.getByRole('button', { name: 'Reference' }).click()
  await expect(h.locator('tbody th').first()).toHaveText('claim-289')
})
test('empty queue and personal history', async ({ page }) => {
  await fixture(page, { empty: true })
  await open(page)
  await expect(queue(page)).toContainText('No pending decisions in this space.')
  await expect(page.getByText(/No corrections yet. Review decisions above/)).toBeVisible()
})
test('dashboard to expert panel and back', async ({ page }) => {
  await fixture(page)
  await visit(page)
  await page.locator('.space-card').first().locator('.space-link').click()
  await page.locator('main').getByRole('link', { name: 'Expert Panel', exact: true }).click()
  await expect(page).toHaveURL(/spaces\/s1\/expert$/)
  await page.getByRole('link', { name: 'Back to Claims intake' }).click()
  await expect(page).toHaveURL(/spaces\/s1$/)
})
test('mobile drawer fills viewport and submit stays reachable', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 700 })
  await fixture(page)
  await open(page)
  const cards = queue(page).getByRole('article')
  expect((await cards.first().boundingBox())!.x).toBe((await cards.nth(1).boundingBox())!.x)
  await cards.first().getByRole('button', { name: 'Correct' }).click()
  const drawer = page.getByRole('dialog')
  expect(await drawer.boundingBox()).toMatchObject({ x: 0, y: 0, width: 375, height: 700 })
  await drawer.getByRole('combobox').selectOption('Review')
  await drawer.getByRole('button', { name: 'Submit correction' }).click()
  await expect(drawer).toBeHidden()
})
for (const width of [375, 1440])
  for (const mode of ['light', 'dark'] as const)
    test('expert panel ' + width + ' ' + mode, async ({ page }) => {
      await page.emulateMedia({ colorScheme: mode })
      await page.setViewportSize({ width, height: 900 })
      await fixture(page)
      await open(page)
      await expect(page.locator('html')).toHaveAttribute('data-theme', mode)
      await expect(chart(page)).toBeVisible()
      await expect(page.getByRole('region', { name: 'My corrections' }).locator('tbody tr')).toHaveCount(
        1
      )
      await expect(queue(page).getByRole('article')).toHaveCount(2)
      await expect(page.getByLabel('Gate CLOSED')).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
      const dir = resolve('artifacts', 'expert-panel')
      await mkdir(dir, { recursive: true })
      await page.screenshot({
        path: resolve(dir, width + '-' + mode + '.png'),
        fullPage: true,
        animations: 'disabled',
      })
    })

test('issuance badges include both medium boundaries and unmeasured receipts', async ({ page }) => {
  await fixture(page, { count: 5, uncertaintyCases: true })
  await open(page)
  const q = queue(page)
  await expect(q.getByText(/^High uncertainty/)).toHaveCount(1)
  await expect(q.getByText(/^Medium uncertainty/)).toHaveCount(2)
  await expect(q.getByText(/^Low uncertainty/)).toHaveCount(1)
  await expect(q.getByText('Uncertainty unavailable')).toBeVisible()
})
test('sort toggle reads newest and can restore uncertainty order', async ({ page }) => {
  await fixture(page, { count: 5, uncertaintyCases: true })
  await open(page)
  const first = queue(page).getByRole('article').first()
  await expect(first).toHaveAccessibleName('claim-299')
  await page.getByLabel('Review order').selectOption('newest')
  await expect(first).toHaveAccessibleName('claim-301')
  await page.getByLabel('Review order').selectOption('uncertainty')
  await expect(first).toHaveAccessibleName('claim-299')
  await first.getByRole('button', { name: 'Confirm Outcome' }).click()
  await expect(queue(page).getByText('Reviewed', { exact: true })).toBeVisible()
  await page.getByLabel('Review order').selectOption('newest')
  await expect(first).toHaveAccessibleName('claim-301')
  await expect(queue(page).getByRole('article', { name: 'claim-299' })).toHaveCount(0)
})
test('under-budget queue displays the server warning', async ({ page }) => {
  await fixture(page, { belowBudget: true })
  await open(page)
  await expect(queue(page).getByRole('status')).toContainText('Verification rate 2.3% is below the 5% threshold')
})
test('mobile review badges fit inside each receipt', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await fixture(page, { count: 5, uncertaintyCases: true, belowBudget: true })
  await open(page)
  const q = queue(page)
  await expect(q.getByText('Uncertainty unavailable')).toBeVisible()
  expect(await q.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  expect(await q.locator('.expert-receipt').evaluateAll(rows => rows.every(el => el.scrollWidth <= el.clientWidth))).toBe(true)
})
