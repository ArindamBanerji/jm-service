import { expect, test } from '@playwright/test'
import { visit, workspace } from './workspace-fixture'

const chainRedesignMessage = 'Chain transfer is being redesigned based on validation results. Existing chains and history remain visible.'

test('Starter sees the read-only chain redesign state', async ({page}) => {
  await workspace(page, {noChains: true})
  await page.route('**/jm/v1/usage', route => route.fulfill({json: {plan: 'starter', scored: 0, quota: 50000}}))
  await visit(page, 'spaces/s1', '#chains')
  await expect(page.getByText(chainRedesignMessage)).toBeVisible()
  await expect(page.getByRole('button', {name: 'Link Spaces'})).toHaveCount(0)
})

test('Free sees the read-only chain redesign state', async ({page}) => {
  await workspace(page, {count: 1})
  await visit(page, 'spaces/s1', '#chains')
  await expect(page.getByText(chainRedesignMessage)).toBeVisible()
  await expect(page.getByRole('button', {name: 'Link Spaces'})).toHaveCount(0)
})
