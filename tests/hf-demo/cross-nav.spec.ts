import { expect, test, type Page } from '@playwright/test'
import { follow, open, origin } from './suite'

const files=['index.html','brain_demo.html','expert.html']
async function checkNav(page: Page, current: string) {
  const nav=page.locator('.jm-nav')
  await expect(nav).toBeVisible()
  for (const file of ['brain.html',...files]) await expect(nav.locator('a[href="'+file+'"]')).toBeVisible()
  const active=nav.locator('[aria-current="page"]')
  await expect(active).toHaveAttribute('href',current)
  const color=await active.evaluate(e=>getComputedStyle(e).backgroundColor)
  expect(color).not.toBe(await nav.locator('.jm-nav-link:not([aria-current])').first().evaluate(e=>getComputedStyle(e).backgroundColor))
}
test('F9: Brain to Expert to family landing page', async ({page}) => {
  await open(page,'brain_demo.html')
  await checkNav(page,files[1])
  await follow(page,page.locator('.jm-nav').getByRole('link',{name:'Expert Demo'}),'expert.html')
  await checkNav(page,files[2])
  // JM is the family landing link. Product opens the hosted application.
  await follow(page,page.locator('.jm-nav a[href="brain.html"]'),'brain.html')
  await expect(page.locator('.hero h1')).toBeVisible()
})
test('F9: JE destination also exposes the shared family navigation', async ({page}) => {
  await open(page,files[0])
  await checkNav(page,files[0])
})
for (const [file,title] of [
  ['index.html',/Score & Watch/], ['brain_demo.html',/JM Enterprise Brain/], ['expert.html',/Three Layers, One Brain/],
] as const) test('F10: landing link reaches ' + file, async ({page}) => {
    await open(page,'brain.html')
    const link=page.getByRole('navigation',{name:'Explore the JM demos'}).locator('a[href="'+origin+'/'+file+'"]')
    await follow(page,link,file)
    await expect(page.getByRole('heading',{name:title,level:1})).toBeVisible()
})
test('F11: bottom onward link opens Expert Demo', async ({page}) => {
  await open(page,'brain_demo.html')
  const link=page.locator('.jm-explore a[href="expert.html"]')
  await link.scrollIntoViewIfNeeded()
  await expect(link).toBeInViewport()
  await follow(page,link,'expert.html')
  await expect(page.getByRole('heading',{name:'Three Layers, One Brain'})).toBeVisible()
})
