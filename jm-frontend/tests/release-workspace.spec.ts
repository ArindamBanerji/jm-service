import { expect, test } from '@playwright/test'
import { visit, workspace } from './workspace-fixture'

for (const width of [375, 768, 1440]) {
  test(`gate deep link survives reload and keyboard navigation at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 840 })
    await page.emulateMedia({ colorScheme: 'dark' })
    await workspace(page)
    await visit(page, 'spaces/s1', '#gate')
    await page.reload()
    const nav = page.getByRole('navigation', { name: 'Space sections' })
    await expect(nav.getByRole('link', { name: 'gate', exact: true })).toHaveAttribute('aria-current', 'page')
    const decisions = nav.getByRole('link', { name: 'decisions', exact: true })
    await decisions.focus()
    await decisions.press('Enter')
    await expect(page.locator('tbody tr')).toHaveCount(20)
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
  })
}
