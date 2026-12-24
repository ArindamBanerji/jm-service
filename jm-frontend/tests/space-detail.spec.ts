import { test, expect } from '@playwright/test'
import { workspace, visit, capture, receipt } from './workspace-fixture'

test('configuration, named breadcrumbs and overview gate table', async ({ page }) => {
  await workspace(page)
  await visit(page, 'spaces/s1')
  await expect(page.getByRole('navigation', { name: 'Breadcrumb' })).toContainText('Claims intake')
  await expect(page.getByRole('region', { name: 'Space configuration' })).toContainText(
    'Confidence, Exposure'
  )
  await expect(page.getByRole('region', { name: 'Category gates' }).getByRole('row')).toHaveCount(3)
  await expect(page.getByRole('img', { name: 'Accuracy trend', exact: true })).toBeVisible()
  await page
    .getByRole('navigation', { name: 'Breadcrumb' })
    .getByRole('link', { name: 'Dashboard' })
    .click()
  await expect(page).toHaveURL(/brain\/$/)
})
test('tabs update hash and render selected content', async ({ page }) => {
  await workspace(page)
  await visit(page, 'spaces/s1')
  for (const tab of ['decisions', 'gate', 'feedback']) {
    const link = page
      .getByRole('navigation', { name: 'Space sections' })
      .getByRole('link', { name: tab, exact: true })
    await link.click()
    await expect(link).toHaveAttribute('aria-current', 'page')
    await expect(page).toHaveURL(new RegExp('#' + tab + '$'))
  }
})
test('direct decisions link paginates across API cursors', async ({ page }) => {
  await workspace(page)
  await visit(page, 'spaces/s1', '#decisions')
  await expect(page.locator('tbody tr')).toHaveCount(20)
  await page.getByRole('button', { name: 'Next' }).click()
  await expect(page.locator('tbody tr')).toHaveCount(7)
  await page.getByRole('button', { name: 'Previous' }).click()
  await expect(page.locator('tbody tr')).toHaveCount(20)
})
test('category, tier and date filters cover all pages', async ({ page }) => {
  await workspace(page)
  await visit(page, 'spaces/s1', '#decisions')
  await page.getByLabel('Category').selectOption('Priority')
  await expect(page.locator('tbody tr')).toHaveCount(13)
  await page.getByRole('combobox', { name: 'Tier', exact: true }).selectOption('ACT')
  await expect(page.getByText('No matching decisions.')).toBeVisible()
  await page.getByRole('combobox', { name: 'Tier', exact: true }).selectOption('')
  await page.getByLabel('Through (UTC)').fill('2026-12-01')
  await expect(page.getByText('No matching decisions.')).toBeVisible()
})
test('receipt expands with factors, probabilities and distances', async ({ page }) => {
  await workspace(page)
  await visit(page, 'spaces/s1', '#decisions')
  await page.getByRole('button', { name: 'case-101' }).click()
  await expect(page.getByText('Confidence 0.7 · Exposure 0.4')).toBeVisible()
  await expect(page.getByText(/distance 0.24 · probability 81%/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Copy receipt ' + receipt, exact: true })).toBeVisible()
})
test('empty decisions link to scoped expert panel', async ({ page }) => {
  await workspace(page, { emptyLedger: true })
  await visit(page, 'spaces/s1', '#decisions')
  await expect(
    page.getByRole('region', { name: 'Decisions' }).getByRole('link', { name: 'Expert Panel' })
  ).toHaveAttribute('href', /spaces\/s1\/expert$/)
})
test('gate cards display measured progress and verification floor', async ({ page }) => {
  await workspace(page)
  await visit(page, 'spaces/s1', '#gate')
  const cards = page.locator('.gate-card')
  await expect(cards).toHaveCount(2)
  await expect(cards.nth(1).locator('.gate-progress-bar')).toHaveAttribute('value', '0.3')
  await expect(cards.nth(1)).toContainText('14 more verifications')
})
test('submit a correction and refresh history and totals', async ({ page }) => {
  const { writes } = await workspace(page, { emptyFeedback: true })
  await visit(page, 'spaces/s1', '#feedback')
  await expect(page.getByText('No corrections yet.')).toBeVisible()
  await page.getByRole('button', { name: 'Submit Correction' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Receipt ID').fill(receipt)
  await dialog.getByLabel('Corrected action').selectOption('Review')
  await dialog.getByRole('button', { name: 'Submit', exact: true }).click()
  await expect(page.locator('tbody')).toContainText('Approve → Review')
  await expect(page.locator('tbody')).toContainText('34% → 38%')
  await expect(page.locator('dt', { hasText: 'Acceptance rate' }).locator('..').locator('dd')).toHaveText('100%')
  expect(writes).toEqual([
    { path: 'spaces/s1/feedback', body: { receipt_id: receipt, correct_action: 'Review' } },
  ])
})
test('incoming chain includes factor map and source propagation events', async ({ page }) => {
  await workspace(page)
  await visit(page, 'spaces/s2', '#chains')
  await expect(page.getByRole('region', { name: 'Connections' })).toContainText('Confidence → Exposure')
  await expect(page.getByRole('region', { name: 'Propagation log' })).toContainText(receipt.slice(0, 8) + '…')
})
test('transfer previews donor and target before explicit confirmation', async ({ page }) => {
  const { writes } = await workspace(page)
  await visit(page, 'spaces/s1', '#transfers')
  await expect(page.getByText('Ready to transfer')).toBeVisible()
  await page.getByRole('button', { name: 'New Transfer' }).click()
  await page.getByLabel('Target space').selectOption('s2')
  await expect(page.getByText('Donor · Claims intake')).toBeVisible()
  await expect(page.getByText('Target · Payment review')).toBeVisible()
  expect(writes).toHaveLength(0)
  await page.getByRole('button', { name: 'Confirm transfer' }).click()
  await expect(page.getByText('Transfer completed.')).toBeVisible()
  expect(writes).toEqual([
    { path: 'spaces/s2/transfer/apply', body: { donor_space_id: 's1', confirm_overwrite: false } },
  ])
})
test('scrollable tabs on mobile', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await workspace(page)
  await visit(page, 'spaces/s1')
  const tabs = page.getByRole('navigation', { name: 'Space sections' })
  await expect(tabs).toBeVisible()
  expect(await tabs.evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true)
  await tabs.getByRole('link', { name: 'transfers' }).click()
  await expect(page.getByRole('heading', { name: 'Transfer history' })).toBeVisible()
})
test('timeline failure keeps other overview data available', async ({ page }) => {
  await workspace(page, { fail: 'spaces/s1/dashboard/timeline' })
  await visit(page, 'spaces/s1')
  await expect(page.getByRole('region', { name: 'Category gates' }).getByRole('table')).toBeVisible()
  await page
    .getByRole('region', { name: 'Conservation history' })
    .getByRole('button', { name: 'Retry' })
    .click()
  await expect(page.getByRole('img', { name: 'Signal and threshold over time' })).toBeVisible()
})
for (const width of [375, 768, 1440])
  for (const mode of ['light', 'dark'] as const)
    test('overview ' + width + ' ' + mode, async ({ page }) =>
      capture(page, 'space-detail', width, mode)
    )
