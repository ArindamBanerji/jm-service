import { expect, test } from '@playwright/test'
import { createWizardSpace } from './wizard-fixture'

for (const learned of [true, false]) test('verification explains learned=' + learned, async ({page}) => {
  await createWizardSpace(page)
  await page.route('**/s1/verify', route => {
    expect(route.request().postDataJSON().receipt_id).toBe('receipt-1')
    return route.fulfill({json: {verdict: 'CONFIRM', learned, reason: 'Service explanation'}})
  })
  await page.getByRole('button', {name: 'Score', exact: true}).click()
  await page.getByRole('button', {name: 'Continue to verification'}).click()
  await expect(page.getByRole('button', {name: 'Verify', exact: true})).toBeDisabled()
  await page.getByLabel('What actually happened?').selectOption('approve')
  await page.getByRole('button', {name: 'Verify', exact: true}).click()
  await expect(page.getByText(learned ? 'Verification recorded — scoring updated for this category.' :
    'Verification recorded — the conservation gate requires more evidence before updating scoring.')).toBeVisible()
  await expect(page.getByText('Service explanation')).toBeVisible()
  await expect(page.getByRole('link', {name: /View gate progress/})).toHaveAttribute('href', /spaces\/s1#gate$/)
  await page.getByRole('button', {name: 'Finish setup'}).click()
  await page.reload()
  await expect(page.getByRole('button', {name: 'Get Started'})).toBeVisible()
})
