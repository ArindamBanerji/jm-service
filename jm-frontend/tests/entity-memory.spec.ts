import { expect, test } from '@playwright/test'
import { pathToFileURL } from 'node:url'
import { resolve } from 'node:path'
import { workspace, visit } from './workspace-fixture'

for (const width of [375,1440]) {
  test('Entity Memory review and confirmed reset at '+width, async ({page})=>{
    await page.setViewportSize({width,height:900})
    await workspace(page,{count:1})
    let count=100
    const row=()=>({entity_id:'North Mill',count,mean:.7,offset:.12,last_updated:'2026-12-20T00:00:00Z',
      status:count?'reset_recommended':'stable'})
    await page.route('**/s1/entity-memory',r=>r.fulfill({json:{entities:[row()]}}))
    await page.route('**/s1/entity-memory/North%20Mill',r=>r.fulfill({json:{...row(),trend:count?[.8,.5]:[],
      shrinkage_weight:count?.95:0,step_change:{recommendation:row().status}}}))
    await page.route('**/s1/entities/North%20Mill/reset',r=>{
      expect(r.request().postDataJSON()).toEqual({confirm:true});count=0
      return r.fulfill({json:{reset:true}})
    })
    await visit(page)
    const summary=page.getByRole('region',{name:'Entity Memory',exact:true})
    await expect(summary).toContainText('1 entity tracked')
    await expect(summary).toContainText('1 active alert')
    await summary.getByRole('link').click()
    await expect(page).toHaveURL(/\/spaces\/s1\/entities$/)
    await expect(page.getByRole('navigation', {name: 'Space sections'}).getByRole('link', {name: 'Entities'})).toHaveAttribute('aria-current', 'page')
    await page.getByRole('button',{name:'North Mill'}).click()
    await expect(page.getByText(/Shrinkage weight 0.95/)).toContainText('Offset 0.120')
    await expect(page.getByRole('img',{name:/Quality trend/})).toBeVisible()
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width)
    await page.getByRole('button',{name:'Reset entity memory'}).click()
    const dialog=page.getByRole('alertdialog')
    await expect(dialog).toBeVisible()
    expect(count).toBe(100)
    await dialog.getByRole('button',{name:'Confirm reset'}).click()
    await expect(page.getByText('No verified qualities yet.')).toBeVisible()
  })
}
test('expert sees the shift on the matching receipt', async ({page}) => {
  await workspace(page)
  await page.route('**/s1/feedback/pending?**', route => route.fulfill({json: {
    has_more:false, items:[{receipt_id:'r1',reference_id:'inspection-42',category:'Standard',
      timestamp:'2026-12-20T00:00:00Z',action:'Review',tier:'SHADOW',confidence:.6,
      factors:{quality:.6},entity_shifted:true}]
  }}))
  await visit(page,'spaces/s1/expert')
  await expect(page.getByRole('article',{name:'inspection-42'})).toContainText('Entity quality shift')
})

test('table changes order on count and name', async ({page}) => {
  await workspace(page,{count:1})
  const base={mean:.5,offset:0,status:'stable',last_updated:'2026-12-20T00:00:00Z'}
  await page.route('**/s1/entity-memory', route=>route.fulfill({json:{entities:[
    {...base,entity_id:'B Mill',count:12},{...base,entity_id:'A Mill',count:3}]}}))
  await visit(page,'spaces/s1','#entities')
  const table=page.getByRole('table')
  await expect(table.locator('tbody tr').first()).toContainText('B Mill')
  await table.getByRole('button',{name:'Name',exact:true}).click()
  await expect(table.locator('tbody tr').first()).toContainText('A Mill')
})

test('demo shows seeded entities and a shift',async({page})=>{
  await page.goto(pathToFileURL(resolve('../experiments/je-demo/brain_demo.html')).href)
  await page.getByRole('button',{name:'Entity Memory',exact:true}).click()
  const panel=page.locator('#panel-entity-memory')
  await expect(panel).toBeVisible()
  await expect(panel.getByRole('row').filter({hasText:'North Mill'})).toContainText('Quality shift')
  await expect(panel.getByRole('row').filter({hasText:'East Forge'})).toContainText('Stable')
})
