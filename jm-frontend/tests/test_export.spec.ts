import { expect, test } from '@playwright/test'
import { visit, workspace } from './workspace-fixture'
import { csvText } from '../src/pages/exportCsv'

test('CSV conversion quotes commas, quotes, and line breaks', () => {
  expect(csvText([{ name: 'A, "quoted"', note: 'line one\nline two' }])).toBe(
    'name,note\r\n"A, ""quoted""","line one\nline two"\r\n'
  )
})

test('space export offers three CSV choices and downloads data', async ({ page }) => {
  await workspace(page)
  await page.route('**/jm/v1/spaces/s1/export*', (route) => route.fulfill({
    contentType: 'text/csv', body: 'receipt_id,action\r\nr1,Approve\r\n',
  }))
  await visit(page, 'spaces/s1')
  const exportType = page.getByLabel('Export type')
  await expect(exportType.locator('option')).toHaveText([
    'Decisions (CSV)', 'Verifications (CSV)', 'Expert Corrections (CSV)',
  ])
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export', exact: true }).click()
  await expect((await download).suggestedFilename()).toMatch(/Claims_intake_decisions_\d{4}-\d{2}-\d{2}\.csv$/)
})

test('expert panel exposes a queue CSV export', async ({ page }) => {
  await workspace(page)
  await page.route('**/jm/v1/spaces/s1/feedback/pending**', (route) => route.fulfill({ json: { items: [], has_more: false } }))
  await visit(page, 'spaces/s1/expert')
  await expect(page.getByRole('button', { name: 'Export Queue (CSV)' })).toBeVisible()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export Queue (CSV)' }).click()
  await expect((await download).suggestedFilename()).toMatch(/Claims_intake_queue_\d{4}-\d{2}-\d{2}\.csv$/)
})
