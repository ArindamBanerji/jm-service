import { expect, test } from '@playwright/test'
import { visit, workspace } from './workspace-fixture'

for (const width of [375, 768, 1440]) {
  for (const mode of ['light', 'dark'] as const) {
    test(`workspace data at ${width}px in ${mode}`, async ({page}) => {
      await page.setViewportSize({width, height: 900})
      await page.emulateMedia({colorScheme: mode})
      await workspace(page, {count: 1})
      const tenant = '6c7af491-0159-4726-9c70-97dfe3cefafe'
      await page.route('**/v1/usage*', route => route.fulfill({json: {
        tenant_id: tenant, plan: 'free', scored: 1, quota: 10000, key_role: 'owner',
      }}))
      await page.route('**/v1/spaces', route => route.fulfill({json: {items: [{id: 's1', config: {
        name: 'enterprise-brain-demo', categories: ['Standard'], actions: ['Review'],
        factors: Array.from({length: 6}, (_, i) => 'factor_' + (i + 1)),
      }}], next_cursor: null}}))
      await page.addInitScript(() => Object.defineProperty(navigator, 'clipboard', {
        value: {writeText: async (value: string) => {document.body.dataset.copied = value}},
      }))
      const requests: string[] = []
      page.on('request', req => { if (req.url().includes('/v1/')) requests.push(req.url()) })
      for (const [path, label] of [['./', 'Dashboard'], ['settings', 'Settings'], ['spaces/s1/expert', 'Expert Panel'],
        ['spaces/s1', 'enterprise-brain-demo'], ['billing', 'Billing']]) {
        await visit(page, path)
        await expect(page.getByRole('heading', {name: label, exact: true}).first()).toBeVisible()
        await page.waitForLoadState('networkidle')
        await expect(page.locator('html')).toHaveAttribute('data-theme', mode)
        expect(await page.locator('.tenant').textContent()).toContain('6c7af491…')
        expect(await page.locator('.tenant').textContent()).not.toContain(tenant)
        if (path === './') {
          if (width === 375) await page.getByRole('button', {name:'Open navigation'}).click()
          await page.locator('.tenant').hover()
          await page.getByRole('button', {name:'Copy tenant ID'}).click()
          await expect(page.locator('body')).toHaveAttribute('data-copied', tenant)
          if (width === 375) await page.keyboard.press('Escape')
        }
        if (path === 'settings') await expect(page.locator('main')).toContainText(tenant)
        if (path === 'spaces/s1') await expect(page.getByLabel('Space configuration')).toContainText('Documentation quality, Supplier history, Amount variance, Approval pattern, Timing risk, Compliance score')
        if (path === 'billing') await expect(page.getByRole('alert')).toContainText('Billing data temporarily unavailable')
        const before = requests.length
        await page.setViewportSize({width: width === 375 ? 1440 : 375, height: 900})
        await page.emulateMedia({colorScheme: mode === 'light' ? 'dark' : 'light'})
        await expect(page.locator('html')).not.toHaveAttribute('data-theme', mode)
        await expect(page.getByRole('heading', {name: label, exact: true}).first()).toBeVisible()
        expect(requests.length).toBe(before)
        await page.setViewportSize({width, height: 900})
        await page.emulateMedia({colorScheme: mode})
      }
    })
  }
}
