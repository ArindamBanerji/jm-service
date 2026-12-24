import { expect, test } from '@playwright/test'
import { createWizardSpace } from './wizard-fixture'

test('reload resumes the space, factor values and scored receipt; start over clears the draft', async ({page}) => {
  const creates = await createWizardSpace(page)
  await page.getByRole('slider').first().press('End')
  await page.reload()
  await expect(page.getByRole('slider').first()).toHaveValue('1')
  await expect(page.getByText(/First claims desk · Category/)).toBeVisible()
  await page.getByRole('button', {name: 'Score', exact: true}).click()
  await page.getByRole('button', {name: 'Continue to verification'}).click()
  await page.getByLabel('What actually happened?').selectOption('review')
  await page.reload()
  await expect(page.getByLabel('What actually happened?')).toHaveValue('review')
  expect(creates()).toBe(1)
  await page.getByRole('button', {name: 'Start over'}).click()
  await page.reload()
  await expect(page.getByRole('button', {name: 'Get Started'})).toBeVisible()
})

test('discard a draft if its space is missing from the authenticated workspace', async ({page}) => {
  await createWizardSpace(page)
  await page.route('**/jm/v1/spaces', route => route.fulfill({json: {items: [], next_cursor: null}}))
  await page.reload()
  await expect(page.getByRole('button', {name: 'Get Started'})).toBeVisible()
})
