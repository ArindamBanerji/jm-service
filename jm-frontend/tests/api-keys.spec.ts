import { expect, test } from '@playwright/test'
import { visit, workspace } from './workspace-fixture'

test('owner can issue, label and revoke a scoring key', async ({page}) => {
  await workspace(page)
  await page.route('**/usage?details=true', r => r.fulfill({json: {key_role: 'owner', key_id: 'owner-id'}}))
  await page.route('**/tenants/operations/keys', r => {
    expect(r.request().method()).toBe('POST')
    expect(r.request().postDataJSON()).toEqual({role: 'scorer'})
    return r.fulfill({status: 201, json: {key_id: 'new-id', api_key: 'issued-for-test'}})
  })
  let revocations = 0
  await page.route('**/tenants/operations/keys/new-id', r => {
    expect(r.request().method()).toBe('DELETE')
    revocations++
    return r.fulfill({status: 204})
  })
  await visit(page, 'keys')
  await expect(page.locator('main').getByText('2,840 / 10,000')).toBeVisible()
  await expect(page.getByRole('link', {name: 'Upgrade'})).toHaveAttribute('href', /billing$/)
  await page.getByLabel('Key name').fill('Eval pipeline')
  await page.getByRole('button', {name: 'Create new key'}).click()
  const card = page.getByRole('article').filter({has: page.getByRole('heading', {name: /pipeline/i})})
  await expect(card).not.toContainText('issued-for-test')
  await card.getByRole('button', {name: 'Reveal'}).click()
  await expect(card).toContainText('issued-for-test')
  expect(await page.evaluate(() => JSON.stringify(localStorage))).not.toContain('issued-for-test')
  await card.getByRole('button', {name: 'Edit label'}).click()
  await card.getByLabel('Key label').fill('Nightly pipeline')
  await card.getByRole('button', {name: 'Save label'}).click()
  await page.reload()
  await expect(card.getByRole('heading', {name: 'Nightly pipeline'})).toBeVisible()
  await card.getByRole('button', {name: 'Revoke'}).click()
  await page.getByRole('button', {name: 'Cancel'}).click()
  expect(revocations).toBe(0)
  await card.getByRole('button', {name: 'Revoke'}).click()
  await page.getByRole('button', {name: 'Confirm revocation'}).click()
  await expect(card.getByText('Revoked', {exact: true})).toBeVisible()
  expect(revocations).toBe(1)
})

test('read-only key view fits mobile and skips owner controls', async ({page}) => {
  await page.setViewportSize({width: 375, height: 812})
  await workspace(page)
  await page.route('**/usage?details=true', r => r.fulfill({json: {key_role: 'scorer'}}))
  await visit(page, 'keys')
  await expect(page.getByRole('button', {name: 'Reveal'})).toBeVisible()
  await expect(page.getByRole('button', {name: 'Create new key'})).toHaveCount(0)
  await expect(page.getByRole('button', {name: 'Revoke'})).toHaveCount(0)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(375)
})
