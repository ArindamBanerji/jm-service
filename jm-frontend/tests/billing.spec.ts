import { expect, test } from '@playwright/test'
import { visit, workspace } from './workspace-fixture'

for (const [scored, severity] of [[8000, 'warning'], [9500, 'critical']] as const) {
  test('monthly usage at ' + scored + ' offers checkout', async ({ page }) => {
    await workspace(page, { count: 0 })
    await page.route('**/v1/usage', route => route.fulfill({
      json: { tenant_id: 't1', plan: 'free', scored, quota: 10000 },
    }))
    await page.route('**/v1/billing/checkout', route => {
      expect(route.request().method()).toBe('POST')
      expect(route.request().postDataJSON()).toEqual({ tier: 'starter' })
      return route.fulfill({ json: { checkout_url: null, message: 'Contact sales' } })
    })
    await visit(page)
    const usage = page.getByRole('region', { name: 'Monthly usage' })
    await expect(usage.getByRole('progressbar')).toHaveClass('usage-' + severity)
    await usage.getByRole('link', { name: 'Upgrade' }).click()
    const plans = page.getByRole('dialog')
    await plans.getByRole('button', { name: 'Choose starter' }).click()
    await expect(plans.getByRole('status')).toHaveText('Contact sales')
    await plans.getByRole('button', { name: 'Close' }).click()
    await expect(plans).toHaveCount(0)
  })
}

test('tier denial opens plan comparison', async ({ page }) => {
  await workspace(page)
  await page.route('**/v1/spaces/*/chain', route => route.fulfill({
    status: 403, json: { detail: { error: 'tier_required', feature: 'chaining',
      required_tier: 'starter', upgrade_url: '/jm/brain/#pricing' } },
  }))
  await visit(page)
  await expect(page.getByRole('dialog')).toContainText('chaining requires starter')
})
