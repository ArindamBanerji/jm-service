import { expect, test } from '@playwright/test'
import { visit, workspace } from './workspace-fixture'

test('owner with zero spaces can reach Settings, rotate controls and Billing', async ({page}) => {
  await workspace(page, {count: 0})
  await page.route('**/usage?details=true', route => route.fulfill({json: {
    key_role: 'owner', plan: 'free', tenant_id: 'new-account', scored: 0, quota: 10000,
  }}))
  await page.route('**/account/billing', route => route.fulfill({json: {
    current_plan: 'free', monthly_price: 0, currency: 'USD', usage_this_period: {decisions: 0, spaces: 0, entities: 0},
    limits: {decisions: 10000, spaces: 1, entities: 0}, invoices: [], can_cancel: false,
  }}))
  await visit(page, 'settings')
  await expect(page.getByRole('button', {name: 'Rotate API Key'})).toBeVisible()
  await page.getByRole('navigation', {name: 'Main navigation'}).getByRole('link', {name: 'Billing'}).click()
  await expect(page.getByRole('heading', {name: 'Billing', exact: true})).toBeVisible()
  await expect(page.getByRole('region', {name: 'Current plan'})).toContainText('free')
  await expect(page).toHaveURL(/\/billing$/)
})
