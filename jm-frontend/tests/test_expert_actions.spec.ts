import { expect, test } from '@playwright/test'
import { receipt, visit, workspace } from './workspace-fixture'

test('endorsement keeps the decision pending; confirming records the observed action', async ({page}) => {
  await workspace(page)
  let confirmed = false
  const writes: string[] = []
  page.on('request', request => {if (request.method() === 'POST') writes.push(request.url())})
  await page.route('**/s1/feedback/pending?**', route => route.fulfill({json: {has_more: false,
    items: confirmed ? [] : [{receipt_id: receipt, reference_id: 'case-1', timestamp: '2026-12-20T10:00:00Z',
      action: 'Approve', category: 'Standard', tier: 'PROPOSE', confidence: 0.8, uncertainty_score: 0.2}]}}))
  await page.route('**/s1/verify?pending_review=true', route => {
    expect(route.request().postDataJSON()).toMatchObject({receipt_id: receipt, executed_action: 'Approve'})
    confirmed = true
    return route.fulfill({json: {verdict: 'CONFIRM', learned: false}})
  })
  await visit(page, 'spaces/s1/expert')
  const confirm = page.getByRole('button', {name: 'Confirm Outcome'})
  const endorse = page.getByRole('button', {name: 'Endorse'})
  await expect(confirm).toBeVisible()
  await expect(endorse).toBeVisible()
  expect(await confirm.evaluate(el => getComputedStyle(el).backgroundColor)).not.toEqual(
    await endorse.evaluate(el => getComputedStyle(el).backgroundColor))
  await expect(page.getByRole('button', {name: 'Correct', exact: true})).toBeDisabled()
  await expect(page.getByText(/Correction requires factor values/)).toBeVisible()
  await endorse.click()
  await expect(page.getByText('Use Confirm Outcome after observing the actual result.')).toBeVisible()
  expect(writes).toEqual([])
  await confirm.click()
  await expect(page.getByText('Observed outcome recorded.')).toBeVisible()
  expect(writes).toHaveLength(1)
})
