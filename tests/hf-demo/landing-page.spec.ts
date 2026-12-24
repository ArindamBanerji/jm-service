import { expect, test } from '@playwright/test'
import { open } from './suite'

const plans = [['Free','0'],['Starter','49'],['Pro','149'],['Business','399'],['Enterprise','Custom']]
test.beforeEach(async ({page}) => { await open(page,'brain.html') })

test('hero and concept graphic', async ({page}) => {
  await expect(page).toHaveTitle(/Enterprise Brain/i)
  await expect(page.locator('.hero h1')).toHaveText(/Turn Enterprise Experience into Enterprise Intelligence/i)
  const graphic = page.getByAltText(/Enterprise Brain concept/i)
  await expect(graphic).toBeVisible()
  await expect.poll(()=>graphic.evaluate(e=>(e as HTMLImageElement).naturalWidth)).toBeGreaterThan(0)
})
test('five tier names, prices and Free quota', async ({page}) => {
  await expect(page.locator('#pricing .plan')).toHaveCount(5)
  for (const [name,price] of plans) {
    const card = page.locator('#pricing .plan').filter({has:page.getByRole('heading',{name,exact:true})})
    await expect(card).toBeVisible()
    await expect(card.locator('.price')).toHaveText(price==='Custom' ? 'Custom' : '$'+price+(name==='Free'?'':'/month'))
    if (name==='Free') await expect(card).toContainText(/10,000 decisions/i)
  }
})
test('architecture and runnable code example', async ({page}) => {
  await expect(page.getByRole('heading',{name:'How Enterprise Brain becomes infrastructure'})).toBeVisible()
  await expect(page.locator('#getting-started pre').filter({hasText:'JMClient'})).toBeVisible()
})
test('video and legal destinations', async ({page}) => {
  await expect(page.locator('a[href*="youtu.be/"], a[href*="youtube.com/watch"], iframe[src*="youtube.com/embed"]').first()).toBeVisible()
  for (const name of ['Terms','Privacy'])
    await expect(page.getByRole('link',{name,exact:true})).toHaveAttribute('href','https://rgi.dakshineshwari.net/'+name.toLowerCase())
})
test('F7: every tier offers the appropriate next step', async ({page}) => {
  for (const [name] of plans) {
    const cta = page.locator('.plan').filter({has:page.getByRole('heading',{name,exact:true})}).getByRole('link')
    await expect(cta).toBeVisible()
    await expect(cta).toHaveAttribute('href',name==='Free' ? /\/jm\/brain\/#onboarding$/ : /^(mailto:[^?]+\?|https:\/\/[^/]+\/.*checkout)/)
  }
})
test('F8: usable mobile navigation, stacked pricing, contained code scrolling', async ({page},info) => {
  test.skip(info.project.name!=='mobile','375px project')
  expect(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth && document.body.scrollWidth <= innerWidth)).toBe(true)
  const pricingLink = page.locator('header a[href="#pricing"]')
  await expect(pricingLink).toBeInViewport()
  await pricingLink.click()
  await expect(page.locator('#pricing')).toBeInViewport()
  const cards = await page.locator('#pricing .plan').evaluateAll(nodes=>nodes.map(n=>n.getBoundingClientRect().toJSON()))
  expect(cards).toHaveLength(5)
  expect.soft(cards.every((card,i)=>i===0 ||
    (card.top>=cards[i-1].bottom-1 && Math.abs(card.left-cards[0].left)<2)),
    'All five pricing cards should stack in one column at 375px').toBe(true)
  const code = page.locator('#getting-started pre').filter({hasText:'JMClient'})
  expect(await code.evaluate(e=>{
    e.scrollLeft=e.scrollWidth
    return e.scrollLeft>0 && e.getBoundingClientRect().right<=innerWidth
  })).toBe(true)
})
