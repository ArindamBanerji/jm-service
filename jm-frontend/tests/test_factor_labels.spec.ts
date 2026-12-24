import { expect, test } from '@playwright/test'
import { visit, workspace } from './workspace-fixture'

const labels: Record<string, string[]> = {
  'Insurance Claims': ['Documentation completeness', 'Prior claim history', 'Policy coverage match'],
  'Invoice Matching': ['PO line match', 'Amount variance', 'Supplier history'],
  'Security Triage': ['Threat severity', 'Asset criticality', 'Attack vector novelty'],
  'Field Service': ['Equipment criticality', 'Failure probability', 'Parts availability'],
}

test('each domain template uses meaningful factor labels in scoring', async ({ page }) => {
  await workspace(page, { count: 0 })
  await page.route('**/jm/v1/spaces', (route) => route.request().method() === 'POST'
    ? route.fulfill({ status: 201, json: { id: 's1', config: { name: 'Factor test', categories: ['property'], actions: ['approve', 'review'], factors: ['f1', 'f2', 'f3'] } } })
    : route.fulfill({ json: { items: [], next_cursor: null } }))
  await page.route('**/jm/v1/spaces/s1/score', (route) => route.fulfill({ json: {
    receipt_id: 'r1', action: 'approve', category: 'property', confidence: 0.8, tier: 'SHADOW', ranked: [],
  } }))
  await visit(page, 'onboarding')
  await page.getByRole('button', { name: 'Get Started' }).click()
  await page.getByLabel('Space name').fill('Factor test')

  for (const [template, expected] of Object.entries(labels)) {
    await page.getByLabel('Template').selectOption(template)
    await page.getByRole('button', { name: 'Create Space' }).click()
    for (const label of expected) await expect(page.getByText(label, { exact: false })).toBeVisible()
    await page.goto('./onboarding?key=pw-workspace')
    await page.getByRole('button', { name: 'Get Started' }).click()
    await page.getByLabel('Space name').fill('Factor test')
  }
})
