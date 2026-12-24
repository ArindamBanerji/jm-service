import { expect, test } from '@playwright/test'
import { visit, workspace } from './workspace-fixture'

const chainRedesignMessage = 'Chain transfer is being redesigned based on validation results. Existing chains and history remain visible.'

test('chain creation is disabled while existing chains remain readable', async ({page}) => {
  await workspace(page, {noChains: true})
  await page.route('**/jm/v1/usage', route => route.fulfill({json: {plan: 'starter', scored: 0, quota: 50000}}))
  await visit(page, 'spaces/s1', '#chains')

  await expect(page.getByText(chainRedesignMessage)).toBeVisible()
  await expect(page.getByRole('button', {name: 'Link Spaces'})).toHaveCount(0)
  await expect(page.getByRole('region', {name: 'Connections'})).toBeVisible()
  await expect(page.getByRole('region', {name: 'Propagation log'})).toBeVisible()
})

