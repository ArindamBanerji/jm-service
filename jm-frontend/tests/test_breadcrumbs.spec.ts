import { expect, test } from '@playwright/test'
import { visit, workspace } from './workspace-fixture'

test('space detail and expert panel breadcrumbs preserve hierarchy', async ({ page }) => {
  await workspace(page)
  await visit(page, 'spaces/s1', '#chains')
  const crumbs = page.getByRole('navigation', { name: 'Breadcrumb' })
  await expect(crumbs.getByRole('link', { name: 'Dashboard' })).toHaveAttribute('href', /\/jm\/brain\/$/)
  await expect(crumbs.getByRole('link', { name: 'Spaces' })).toHaveAttribute('href', /\/jm\/brain\/spaces$/)
  await expect(crumbs.getByRole('link', { name: 'Claims intake' })).toHaveAttribute('href', /\/jm\/brain\/spaces\/s1$/)
  await expect(crumbs.locator('[aria-current="page"]')).toHaveText('Chains')

  await page.getByRole('link', { name: 'Expert Panel', exact: true }).first().click()
  await expect(page).toHaveURL(/spaces\/s1\/expert$/)
  await expect(page.getByRole('navigation', { name: 'Breadcrumb' }).locator('[aria-current="page"]')).toHaveText('Expert Panel')

  await page.setViewportSize({ width: 375, height: 812 })
  const mobileCrumbs = page.getByRole('navigation', { name: 'Breadcrumb' })
  await expect(mobileCrumbs.locator('li:visible')).toHaveCount(2)
  await expect(mobileCrumbs.getByRole('link', { name: 'Dashboard' })).toBeHidden()
  await expect(mobileCrumbs.getByRole('link', { name: 'Spaces' })).toBeHidden()
})
