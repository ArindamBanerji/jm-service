import { expect, type Page } from '@playwright/test'
import { visit, workspace } from './workspace-fixture'

export async function createWizardSpace(page: Page) {
  await workspace(page, {count: 0})
  let config: Record<string, unknown> | undefined
  let creates = 0
  await page.route('**/jm/v1/spaces', route => {
    if (route.request().method() === 'POST') {
      creates++
      config = route.request().postDataJSON()
      return route.fulfill({status: 201, json: {id: 's1', config}})
    }
    return route.fulfill({json: {items: config ? [{id: 's1', config}] : [], next_cursor: null}})
  })
  await page.route('**/s1/score', route => route.fulfill({json: {
    receipt_id: 'receipt-1', action: 'approve', category: 'property', confidence: 0.8,
    tier: 'SHADOW', ranked: [{action: 'approve', distance: 0.2}],
  }}))
  await visit(page, 'onboarding')
  await page.getByRole('button', {name: 'Get Started'}).click()
  await page.getByLabel('Space name').fill('First claims desk')
  await page.getByRole('button', {name: 'Create Space'}).click()
  await expect(page.getByRole('heading', {name: 'Score a decision'})).toBeVisible()
  return () => creates
}
