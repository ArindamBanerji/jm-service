import { expect, test } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { visit, workspace } from './workspace-fixture'

test('welcome hero introduces Enterprise Brain on a first visit', async ({ page }) => {
  await page.goto('./')
  await expect(page.locator('.welcome-hero').getByRole('heading', { name: 'Enterprise Brain' })).toBeVisible()
  await expect(page.getByLabel('Tenant API key')).toHaveAttribute('type', 'password')
  await expect(page.getByRole('link', {name: /quickstart/})).toHaveAttribute('href', '/docs/quickstart')
})

test('registration link lets a new visitor enter onboarding', async ({ page }) => {
  await workspace(page, {count: 0})
  await page.route('**/jm/register', route => {
    expect(route.request().postDataJSON()).toEqual({email: 'visitor@example.com'})
    return route.fulfill({status: 201, json: {api_key: 'test-signup-key'}})
  })
  await page.goto('./')
  await page.getByRole('link', {name: /Register for a free account/}).click()
  await page.getByLabel('Email address').fill('visitor@example.com')
  await page.getByRole('button', {name: 'Create free account'}).click()
  await expect(page.getByRole('heading', {name: 'Onboarding'})).toBeVisible()
  await expect(page.getByText(/Account created\. Save your owner key/)).toBeVisible()
  await expect(page.getByRole('button', {name: 'Copy API key'})).toBeVisible()
  await workspace(page, {count: 1})
  await page.route('**/s1/dashboard?summary_only=true', route =>
    route.fulfill({json: {total_decisions: 9, verified: 3, accuracy: 1}}))
  await page.goto('./')
  await expect(page.getByRole('region', {name: 'What next'}).getByRole('link', {name: 'Quickstart'})).toBeVisible()
  await page.route('**/s1/dashboard?summary_only=true', route =>
    route.fulfill({json: {total_decisions: 10, verified: 3, accuracy: 1}}))
  await page.reload()
  await expect(page.locator('.space-card')).toContainText('10')
  await expect(page.getByRole('region', {name: 'What next'})).toHaveCount(0)
})

test('welcome offers the interactive demo without a key', async ({ page }) => {
  const host = 'https://abanerji-rgi-demo.static.hf.space'
  for (const status of [404, 200]) {
    await page.route(host + '/brain_demo.html', route => {
      expect(route.request().method()).toBe('HEAD')
      expect(route.request().headers()['x-api-key']).toBeUndefined()
      return route.fulfill({status, headers: {'access-control-allow-origin': '*'}})
    })
    const probe = page.waitForResponse(host + '/brain_demo.html')
    await page.goto('./')
    await probe
    await expect(page.getByRole('link', {name: /Try the interactive demo/})).toHaveAttribute(
      'href', host + (status === 200 ? '/brain_demo.html' : '/expert.html'))
  }
})

test('onboarding explains each template as it is selected', async ({ page }) => {
  await workspace(page, {count: 0})
  await visit(page, 'onboarding')
  await page.getByRole('button', {name: 'Get Started'}).click()
  for (const [name, description] of [
    ['Insurance Claims', 'Route property and liability claims by learned patterns'],
    ['Invoice Matching', 'Score purchase orders and exceptions against supplier history'],
    ['Security Triage', 'Prioritize endpoint and identity alerts by severity and criticality'],
    ['Field Service', 'Schedule and dispatch maintenance by urgency and parts availability'],
    ['Custom', 'Define your own categories, actions, and factors'],
  ]) {
    await page.getByLabel('Template').selectOption(name)
    await expect(page.getByText(description, {exact: true})).toBeVisible()
  }
})

test('pricing dialog shows all five tiers and prices', async ({ page }) => {
  const catalog = execFileSync('python', ['-c',
    'import json; from jm_hosted.routers.pricing import _tier_catalog; print(json.dumps({"tiers": _tier_catalog()}))',
  ], {cwd: '../hosted', encoding: 'utf8'})
  await page.route('**/jm/pricing/api', route => route.fulfill({contentType: 'application/json', body: catalog}))
  await page.goto('./#pricing')
  const dialog = page.getByRole('dialog')
  await expect(dialog.locator('dt')).toHaveText([
    'Free · $0', 'Starter · $49/mo', 'Pro · $149/mo', 'Business · $399/mo', 'Enterprise · Custom',
  ])
  await expect(dialog.locator('dd').nth(1)).toContainText('50,000 decisions/month · 5 spaces')
  await expect(dialog.locator('dd').nth(1)).toContainText('Decision chaining')
  await expect(dialog.locator('dd').nth(2)).toContainText('200,000 decisions/month · 15 spaces')
})
