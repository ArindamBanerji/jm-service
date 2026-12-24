import { expect, test } from '@playwright/test'
import { visit, workspace } from './workspace-fixture'

test('gate tab renders capped verification progress and guidance', async ({ page }) => {
  await workspace(page)
  await visit(page, 'spaces/s1', '#gate')
  const cards = page.locator('.gate-card')
  await expect(cards).toHaveCount(2)
  await expect(cards.nth(0).locator('.gate-progress-bar')).toHaveAttribute('value', '1')
  await expect(cards.nth(0)).toContainText('Gate open')
  await expect(cards.nth(1).locator('.gate-progress-bar')).toHaveAttribute('value', '0.3')
  await expect(cards.nth(1)).toContainText('6 / 20 verified')
  await expect(cards.nth(1)).toContainText('Need 14 more verified outcomes')
})
