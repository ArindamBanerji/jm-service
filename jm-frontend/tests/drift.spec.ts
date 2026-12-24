import {expect, test} from '@playwright/test'
import {visit, workspace} from './workspace-fixture'

for (const psi of [0.05,0.10,0.11,0.25,0.26]) {
  for (const width of [375,1440]) {
    test('drift monitor at PSI '+psi+' and width '+width, async ({page})=>{
      await page.setViewportSize({width,height:900})
      await workspace(page,{count:1,plan:'business'})
      const row = {overall_accuracy:0.82,psi,alert:psi>.25}
      const report = {...row,by_category:{Priority:row},by_entity:{}}
      await page.route('**/s1/drift',route=>route.fulfill({json:report}))
      await page.route('**/s1/drift/history?window=20',route=>route.fulfill({json:{history:[report,report]}}))
      await visit(page)
      const card = page.getByRole('region',{name:'Drift Monitor'})
      await expect(card).toContainText('82.0%')
      await expect(page.getByRole('region',{name:'Monthly usage'})).toBeVisible()
      await expect(page.getByRole('region',{name:'Entity Memory'})).toBeVisible()
      await card.getByRole('link').click()
      await expect(card).toContainText(psi>.25?'Significant':psi>.1?'Moderate':'Stable')
      await expect(card.getByRole('img',{name:/Rolling accuracy by window/})).toBeVisible()
      await expect(card).toContainText('Priority · 82.0%')
      await expect(card).toContainText(psi>.25?'Space-wide drift':'No active alerts.')
      expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width)
      await page.getByRole('link',{name:'gate',exact:true}).click()
      await expect(page.getByRole('heading',{name:'Conservation gates'})).toBeVisible()
    })
  }
}
