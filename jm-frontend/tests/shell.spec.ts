import { expect, test, type Page } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'

const home = 'Dashboard — coming in JM-UI-1'
const spaces = [{ id: 'test-id', config: { name: 'Service operations' } }]
type Fixture = { empty?: boolean; missingAlerts?: boolean; invalid?: boolean; paged?: boolean }

async function fixture(page: Page, options: Fixture = {}) {
  await page.route('**/jm/v1/**', route => {
    const url = new URL(route.request().url())
    if (route.request().headers()['x-api-key'] !== 'pw-tenant' || options.invalid)
      return route.fulfill({ status: 401, json: { detail: 'Invalid key' } })
    if (url.pathname.endsWith('/spaces')) {
      const next = options.paged && !url.searchParams.has('cursor')
      return route.fulfill({ json: {
        items: options.empty ? [] : next ? [{ id: 'first', config: { name: 'Intake' } }] : spaces,
        next_cursor: next ? 'first' : null,
      } })
    }
    if (url.pathname.endsWith('/usage'))
      return route.fulfill({ json: { tenant_id: 'northstar', scored: 1840, quota: 10000 } })
    if (url.pathname.endsWith('/cohorts/alerts') && !options.missingAlerts)
      return route.fulfill({ json: { alerts: [{
        alert_type: 'accuracy_drop', agent_id: 'agent-1', category: 'review', detected_at: '2026-12-20T12:00:00Z',
      }] } })
    return route.fulfill({ status: 404, json: { detail: 'Not found' } })
  })
}

async function visit(page: Page, path = './') {
  await page.goto(path + '?key=pw-tenant')
}
const nav = (page: Page) => page.getByRole('navigation', { name: 'Main navigation' })
const heading = (page: Page, name: string) => page.getByRole('heading', { name, exact: true })

test('shell, identity, navigation, usage and dashboard breadcrumb', async ({ page }) => {
  await fixture(page)
  await visit(page)
  await expect(heading(page, home)).toBeVisible()
  await expect(page.getByText('Enterprise Brain', { exact: true })).toBeVisible()
  for (const name of ['Dashboard', 'Spaces', 'Expert Panel', 'Settings', 'API Docs'])
    await expect(nav(page).getByRole('link', { name, exact: true })).toBeVisible()
  await expect(page.getByRole('navigation', { name: 'Breadcrumb' })).toHaveText('Dashboard')
  await expect(page.getByText('1,840 / 10,000')).toBeVisible()
  await expect(page.getByText('northstar')).toBeVisible()
  await expect(page).not.toHaveURL(/key=/)
})

for (const [link, expected] of [['Dashboard', home], ['Spaces', 'Spaces — coming in JM-UI-2'],
  ['Expert Panel', 'Expert Panel — coming in JM-UI-3'], ['Settings', 'Settings — coming in JM-UI-4']]) {
  test('navigate to ' + link, async ({ page }) => {
    await fixture(page)
    await visit(page, 'onboarding')
    const target = nav(page).getByRole('link', { name: link, exact: true })
    await target.focus()
    await page.keyboard.press('Enter')
    await expect(heading(page, expected)).toBeVisible()
    await expect(target).toHaveAttribute('aria-current', 'page')
    await expect(page.getByRole('img', { name: /placeholder/ })).toBeVisible()
  })
}

test('paginated spaces expand and navigate by name', async ({ page }) => {
  await fixture(page, { paged: true })
  await visit(page)
  await page.getByRole('button', { name: 'Expand spaces' }).click()
  await expect(nav(page).getByText('Intake')).toBeVisible()
  await nav(page).getByRole('link', { name: 'Service operations' }).click()
  await expect(heading(page, 'Space details — coming in JM-UI-2')).toBeVisible()
})

test('deep link, named breadcrumbs, and parent navigation', async ({ page }) => {
  await fixture(page)
  await visit(page, 'spaces/test-id/expert')
  const crumbs = page.getByRole('navigation', { name: 'Breadcrumb' })
  await expect(heading(page, 'Expert Panel — coming in JM-UI-3')).toBeVisible()
  await expect(crumbs.locator('li')).toHaveText(['Dashboard', 'Service operations', 'Expert'])
  await crumbs.getByRole('link', { name: 'Service operations' }).click()
  await page.reload()
  await expect(heading(page, 'Space details — coming in JM-UI-2')).toBeVisible()
  await crumbs.getByRole('link', { name: 'Dashboard' }).click()
  await expect(heading(page, home)).toBeVisible()
})

test('mobile drawer opens, traps focus and closes on navigation', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await fixture(page)
  await visit(page)
  await expect(nav(page)).toBeHidden()
  const menu = page.getByRole('button', { name: 'Open navigation' })
  await menu.click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(menu).toBeFocused()
  await menu.click()
  await nav(page).getByRole('link', { name: 'Settings' }).click()
  await expect(nav(page)).toBeHidden()
  await expect(heading(page, 'Settings — coming in JM-UI-4')).toBeVisible()
})

test('theme changes sidebar and persists over reload and system preference', async ({ page }) => {
  await fixture(page)
  await visit(page)
  const background = () => page.locator('.sidebar').evaluate(el => getComputedStyle(el).backgroundColor)
  const light = await background()
  await page.getByRole('button', { name: 'Switch to dark theme' }).click()
  await expect.poll(background).not.toBe(light)
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await page.emulateMedia({ colorScheme: 'dark' })
  await page.getByRole('button', { name: 'Switch to light theme' }).click()
  await expect.poll(background).toBe(light)
})

test('empty tenant enters onboarding from a deep link', async ({ page }) => {
  await fixture(page, { empty: true })
  await visit(page, 'spaces/test-id')
  await expect(page).toHaveURL(/\/jm\/brain\/onboarding$/)
  await expect(heading(page, 'Onboarding — coming in JM-UI-5')).toBeVisible()
})

test('missing or invalid credentials can be replaced', async ({ page }) => {
  await fixture(page)
  await page.goto('./?key=invalid&view=all')
  await expect(page).toHaveURL(/\?view=all$/)
  await expect(page.getByText('Check your tenant API key.')).toBeVisible()
  await page.getByRole('button', { name: 'Change API key' }).click()
  await page.getByLabel('Tenant API key').fill('pw-tenant')
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  await expect(heading(page, home)).toBeVisible()
})

test('cohort alerts open and link to their space', async ({ page }) => {
  await fixture(page)
  await visit(page)
  await page.getByRole('button', { name: 'Notifications, 1 active alerts' }).click()
  await page.getByRole('region', { name: 'Recent alerts' }).getByRole('link').click()
  await expect(heading(page, 'Space details — coming in JM-UI-2')).toBeVisible()
})

test('an unavailable cohort endpoint hides the bell', async ({ page }) => {
  await fixture(page, { missingAlerts: true })
  const response = page.waitForResponse(/cohorts\/alerts$/)
  await visit(page)
  expect((await response).status()).toBe(404)
  await expect(page.getByRole('button', { name: /Notifications/ })).toHaveCount(0)
})

test('unknown route offers dashboard and docs open in a new tab', async ({ page }) => {
  await fixture(page)
  await visit(page, 'missing')
  await page.getByRole('link', { name: 'Back to dashboard' }).click()
  await expect(heading(page, home)).toBeVisible()
  const docs = nav(page).getByRole('link', { name: 'API Docs' })
  await expect(docs).toHaveAttribute('href', '/jm/docs')
  const opened = page.waitForEvent('popup')
  await docs.click()
  await expect(await opened).toHaveURL(/\/jm\/docs$/)
})

for (const width of [375, 768, 1440]) for (const mode of ['light', 'dark'] as const) {
  test('frame at ' + width + ' in ' + mode, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 375 ? 812 : 900 })
    await page.emulateMedia({ colorScheme: mode })
    await fixture(page)
    await visit(page)
    await expect(heading(page, home)).toBeVisible()
    await expect(page.locator('html')).toHaveAttribute('data-theme', mode)
    await expect(page.getByRole('button', { name: /Notifications/ })).toBeVisible()
    if (width === 375) await expect(page.getByRole('button', { name: 'Open navigation' })).toBeVisible()
    else await expect(page.locator('.sidebar')).toHaveCSS('width', width === 768 ? '60px' : '240px')
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
    const dir = resolve('artifacts', 'shell')
    await mkdir(dir, { recursive: true })
    await page.screenshot({ path: resolve(dir, width + '-' + mode + '.png'), animations: 'disabled' })
  })
}
