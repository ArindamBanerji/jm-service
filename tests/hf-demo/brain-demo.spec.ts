import { expect, test, type Page } from '@playwright/test'
import { collectErrors, demoKey, open } from './suite'

const tabs = [
  ['setup','Setup'], ['score','Score'], ['gate','Gate'], ['capital','Capital'],
  ['feedback','Expert'], ['v3','Features'], ['cohorts','Cohort Health'],
  ['chaining','Decision Chaining'], ['log','API Log'], ['scenarios','Scenarios'],
  ['comparison','Compare'], ['drift','Drift'],
] as const
const stops = ['setup','score','gate','entity-memory','feedback','drift','capital']

async function select(page: Page, id: string) {
  const tab = page.locator('#tabs [data-tab="' + id + '"]')
  await tab.click()
  await expect(tab).toHaveClass(/\bactive\b/)
  const panel = page.locator('#panel-' + id)
  await expect(panel).toBeVisible()
  return panel
}
test.beforeEach(async ({page}) => { await open(page, 'brain_demo.html') })

for (const [id, name] of tabs) test('tab: ' + name, async ({page}) => {
  const panel = await select(page, id)
  switch (id) {
    case 'setup':
      await expect(panel.getByLabel('JM API key')).toBeVisible()
      await expect(panel.getByRole('button',{name:'Use demo data'})).toBeVisible()
      break
    case 'score':
      await expect(panel.getByRole('slider').nth(2)).toBeVisible()
      await expect(panel.getByRole('button',{name:'Score',exact:true})).toBeVisible()
      break
    case 'gate':
      await expect(panel.getByRole('heading',{name:'Conservation Gate Status'})).toBeVisible()
      await select(page,'setup')
      await page.locator('#use-sample').click()
      await page.locator('[data-tab="gate"]').click()
      await expect(page.locator('#sample-card')).toContainText('82.67%')
      await expect(page.locator('#sample-card')).toContainText('routine · OPEN')
      break
    case 'capital': await expect(panel.getByRole('heading',{name:'Judgment Capital'})).toBeVisible(); break
    case 'feedback': await expect(panel.getByRole('heading',{name:'Submit Expert Correction'})).toBeVisible(); break
    case 'v3': await expect(panel.getByRole('heading',{name:'Feature Discovery'})).toBeVisible(); break
    case 'cohorts': await expect(panel.getByRole('heading',{name:'Accuracy by agent'})).toBeVisible(); break
    case 'chaining': await expect(panel.getByRole('heading',{name:'Chain configuration'})).toBeVisible(); break
    case 'log': await expect(panel.locator('#api-log')).toBeVisible(); break
    case 'scenarios': await expect(panel.locator('[data-pick]').first()).toBeVisible(); break
    case 'comparison':
      for (const title of ['With Enterprise Brain','Without Enterprise Brain'])
        await expect(panel.getByRole('heading',{name:title,exact:true})).toBeVisible()
      break
    case 'drift': await expect(panel.locator('#demo-drift-summary')).toContainText(/accuracy.*%.*PSI/i); break
  }
})

test('F1: demo data starts the tour', async ({page}) => {
  await page.locator('#use-sample').click()
  await expect(page.locator('#tour-bar')).toBeVisible()
  await expect(page.locator('#tour-step')).toContainText('Step 1 of 7')
})
test('F1: traverse seven stops and see completion', async ({page}) => {
  await page.locator('#use-sample').click()
  if (!await page.locator('#tour-bar').isVisible()) await page.locator('#tour-start').click()
  for (const [i,id] of stops.entries()) {
    await expect(page.locator('#tour-step')).toContainText('Step ' + (i+1) + ' of 7')
    await expect(page.locator('#tabs .tour-current')).toHaveAttribute('data-tab',id)
    await expect(page.locator('#tour-tip')).toBeVisible()
    await expect(page.locator('#sample-card h3')).toBeVisible()
    if (i === 2) await expect(page.locator('#sample-card')).toContainText('124/150')
    if (i === 3) await expect(page.locator('#sample-card')).toContainText('ACME-NEW')
    if (i === 4) {
      await page.getByRole('button', {name:'Confirm Outcome', exact:true}).click()
      await expect(page.locator('#sample-card')).toContainText('125/151')
    }
    if (i === 5) await expect(page.locator('#sample-card')).toContainText('Day 22')
    await page.locator('#tour-next').click()
  }
  await expect(page.locator('#tour-bar')).toBeHidden()
  await expect(page.getByText(/tour (complete|completed|finished)|completed the (guided )?tour/i).first()).toBeVisible()
})
test('F1: dismiss at every stop', async ({page}) => {
  for (let stop=0; stop<7; stop++) {
    await page.locator('#tour-start').click()
    for (let i=0; i<stop; i++) await page.locator('#tour-next').click()
    await page.locator('#tour-end').click()
    await expect(page.locator('#tour-bar')).toBeHidden()
    await expect(page.locator('#tabs .tour-current')).toHaveCount(0)
  }
})
test('F2: authenticate, adjust factors, score and inspect logged request', async ({page}) => {
  const field = page.locator('#api-key')
  await field.fill(await demoKey(field))
  await page.getByRole('button',{name:'Connect',exact:true}).click()
  await expect(page.locator('#space-card')).toBeVisible()
  const panel = await select(page,'score')
  for (const [i,key] of ['Home','End'].entries()) {
    const slider = panel.getByRole('slider').nth(i)
    await slider.press(key)
    await expect(slider).toHaveValue(i ? '100' : '0')
  }
  const [score] = await Promise.all([
    page.waitForResponse(r => r.request().method()==='POST' && /\/spaces\/[^/]+\/score$/.test(new URL(r.url()).pathname)),
    panel.getByRole('button',{name:'Score',exact:true}).click(),
  ])
  expect(score.ok()).toBe(true)
  const result = await score.json()
  expect(result.receipt_id).toBeTruthy()
  await expect(panel.locator('#score-result')).toContainText(result.action)
  await select(page,'log')
  await expect(page.locator('#api-log')).toContainText(/POST .*\/score/)
})
test('F3: navigation activates distinct panels without console errors', async ({page}) => {
  const errors = collectErrors(page)
  const contents = new Set<string>()
  const expected = tabs.map(([id])=>String(id))
  const deployed = await page.locator('#tabs [data-tab]').evaluateAll(nodes=>nodes.map(n=>n.getAttribute('data-tab')!))
  const itinerary = [...expected,...deployed.filter(id=>!expected.includes(id))]
  for (const id of itinerary) {
    const panel = await select(page,id)
    // The two field-demo panels render their headings inside open shadow roots.
    const heading = panel.getByRole('heading').first()
    await expect(heading).toBeVisible()
    await expect(heading).toHaveText(/\S/)
    contents.add((await heading.innerText()).trim())
    await expect(page.locator('.panel.active')).toHaveCount(1)
  }
  expect(contents.size).toBe(itinerary.length)
  expect(errors).toEqual([])
})
test('F4: mobile strip can scroll to both endpoints', async ({page},info) => {
  test.skip(info.project.name!=='mobile','375px project')
  const strip = page.locator('#tabs')
  const buttons = strip.locator('[data-tab]')
  expect(await strip.evaluate(e=>e.scrollWidth > e.clientWidth)).toBe(true)
  for (const last of [true,false]) {
    await strip.evaluate((e,end)=>e.scrollTo({left:end ? e.scrollWidth : 0,behavior:'instant'}),last)
    const tab = last ? buttons.last() : buttons.first()
    await expect(tab).toBeInViewport()
    await tab.click()
    await expect(tab).toHaveClass(/\bactive\b/)
  }
})
