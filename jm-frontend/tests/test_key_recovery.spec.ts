import { expect, test } from '@playwright/test'
import { workspace } from './workspace-fixture'

test('request recovery and reconnect using the replacement owner key', async ({ page }) => {
  await workspace(page, {count: 1})
  const email = 'owner@example.com'
  await page.route('**/auth/recover', route => {
    expect(route.request().postDataJSON()).toEqual({email})
    expect(route.request().headers()['x-api-key']).toBeUndefined()
    return route.fulfill({json: {message: 'Check your inbox'}})
  })
  await page.route('**/auth/recover/confirm', route => {
    expect(route.request().postDataJSON()).toEqual({email, token: 'replacement-token'})
    return route.fulfill({json: {api_key: 'replacement-owner-key'}})
  })
  await page.goto('./')
  await page.getByRole('link', {name: 'Lost your key?'}).click()
  await page.getByLabel('Account email').fill(email)
  await page.getByRole('button', {name: 'Send recovery email'}).click()
  await expect(page.getByRole('status')).toContainText('Recovery email sent')
  await page.getByLabel('Recovery token').fill('replacement-token')
  const connected = page.waitForRequest(r => r.url().endsWith('/v1/spaces'))
  await page.getByRole('button', {name: 'Confirm recovery'}).click()
  expect((await connected).headers()['x-api-key']).toBe('replacement-owner-key')
  await expect(page.locator('.space-card')).toContainText('Claims intake')
  await page.reload()
  await expect(page.locator('.space-card')).toBeVisible()
})

test('email link removes token from address and allows retry after expiry or network loss', async ({page}) => {
  await page.goto('./?recovery_token=expired&email=owner%40example.com')
  await expect(page).toHaveURL(/\/recover$/)
  await expect(page.getByLabel('Recovery token')).toHaveValue('expired')
  await page.route('**/auth/recover/confirm', route => route.fulfill({status: 400, json: {detail: 'expired'}}))
  await page.getByRole('button', {name: 'Confirm recovery'}).click()
  await expect(page.getByRole('alert')).toContainText('Invalid or expired')
  await page.getByRole('button', {name: 'Request a new token'}).click()
  await page.route('**/auth/recover', route => route.abort('failed'))
  await page.getByRole('button', {name: 'Send recovery email'}).click()
  await expect(page.getByRole('alert')).toContainText('Check your connection')
})
