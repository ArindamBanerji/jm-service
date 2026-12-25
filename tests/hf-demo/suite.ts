import { expect, test, type Page, type Locator } from '@playwright/test'

export const origin = process.env.HF_DEMO_ORIGIN || 'https://abanerji-rgi-demo.static.hf.space'
export async function open(page: Page, file: string) {
  const response = await page.goto('/' + file, { waitUntil: 'domcontentloaded' })
  expect(response?.status(), file + ' document status').toBe(200)
  await expect(page).toHaveURL(origin + '/' + file)
}

export function collectErrors(page: Page) {
  const errors: string[] = []
  page.on('console', msg => { if (msg.type() === 'error') errors.push(msg.text()) })
  page.on('pageerror', error => errors.push(error.message))
  return errors
}

export async function demoKey(field: Locator) {
  const candidates = [process.env.HF_DEMO_API_KEY, await field.inputValue(), await field.getAttribute('placeholder')]
  const key = candidates.find(value => value && /^jm_sk_[\w-]+$/.test(value) && !/x{4,}|example|placeholder/i.test(value))
  test.skip(!key, 'Requires a usable demo key or a dedicated HF_DEMO_API_KEY')
  return key!
}

export async function follow(page: Page, link: Locator, file: string) {
  const url = origin + '/' + file
  const [response] = await Promise.all([
    page.waitForResponse(r => r.url() === url && r.request().isNavigationRequest()),
    link.click(),
  ])
  expect(response.status()).toBe(200)
  await expect(page).toHaveURL(url)
}
