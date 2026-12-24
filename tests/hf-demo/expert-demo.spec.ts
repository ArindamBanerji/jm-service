import { expect, test, type Page } from '@playwright/test'
import { collectErrors, demoKey, open } from './suite'

const layers = [
  ['insurance','Layer 1: Institutional Knowledge'], ['clinical','Layer 2: Expert Feedback'],
  ['procurement','Layer 3: Cross-Domain Transfer'], ['proof','The Proof'],
] as const

async function checkLayer(page: Page, [id,title]: typeof layers[number]) {
  const connection = page.locator('details.connection[open] summary')
  if (await connection.isVisible()) await connection.click()
  const tab = page.locator('#tab-' + id)
  await tab.click()
  await expect(tab).toHaveAttribute('aria-selected','true')
  const panel = page.locator('#' + id)
  await expect(panel).toBeVisible()
  await expect(panel.getByRole('heading',{name:title,exact:true})).toBeVisible()
  if (id === 'proof') await expect(panel.getByRole('heading',{name:'Compound accuracy'})).toBeVisible()
  else {
    await expect(panel.locator('.factors li').first()).toBeVisible()
    await expect(panel.locator('[data-op="score"]')).toBeVisible()
    if (id==='clinical') await expect(panel.locator('.choices li').first()).toBeVisible()
    if (id==='procurement') await expect(panel.locator('[data-slot="persona"]')).toContainText(/procurement|Kenji/i)
  }
}
test.beforeEach(async ({page}) => { await open(page,'expert.html') })
for (const layer of layers) test(layer[1], async ({page}) => { await checkLayer(page,layer) })
test('F5: walk through all layers and evidence', async ({page}) => {
  const errors = collectErrors(page)
  for (const layer of layers) await checkLayer(page,layer)
  expect(errors).toEqual([])
})
test('F6: connect and unlock expert review', async ({page}) => {
  const field = page.locator('#api-key')
  const key = await demoKey(field)
  if (!await field.isVisible()) await page.locator('details.connection summary').click()
  await field.fill(key)
  await page.getByRole('button',{name:'Connect',exact:true}).click()
  await expect(page.locator('#connect-form')).toBeHidden()
  await checkLayer(page,layers[1])
  await expect(page.locator('#clinical [data-op="score"]')).toBeEnabled()
})
