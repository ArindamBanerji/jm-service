import { expect, test, type Page } from '@playwright/test'
import { mkdir } from 'node:fs/promises'

async function settings(page:Page, support=true) {
  let spaces=[{id:'claims',config:{name:'Claims review',effective_from:'2026-01-01'}},{id:'invoice',config:{name:'Invoice matching',effective_from:null}}]
  let hooks:{id:string;url:string;active:boolean;events:string[]}[]=[]
  const key='test-settings-1234'
  await page.route('**/jm/v1/**',async route=>{
    const req=route.request(), u=new URL(req.url()), path=u.pathname.split('/jm/v1/')[1]
    if(req.headers()['x-api-key']!==key)return route.fulfill({status:401,json:{}})
    if(path==='spaces')return route.fulfill({json:{items:spaces,next_cursor:null}})
    if(path==='usage')return route.fulfill({json:{tenant_id:'Operations',plan:'pro',key_role:'owner',space_limit:5,quota:50000,scored:1840,
      daily:Array.from({length:30},(_,i)=>({day:'2026-11-'+String(i+1).padStart(2,'0'),count:28+(i*17)%80}))}})
    if(path.endsWith('/overview'))return route.fulfill({json:{total_decisions:1220,gate_status:'OPEN'}})
    if(path.endsWith('/cohorts/alerts'))return route.fulfill({json:{alerts:[]}})
    if(req.method()==='DELETE' && /^spaces\/[^/]+$/.test(path)){
      spaces=spaces.filter(s=>s.id!==path.split('/')[1]);return route.fulfill({status:204,body:''})
    }
    if(support && /^spaces\/[^/]+\/webhooks/.test(path)){
      if(path.endsWith('/test'))return route.fulfill({json:{status_code:204}})
      if(req.method()==='DELETE'){hooks=hooks.filter(h=>!path.endsWith('/'+h.id));return route.fulfill({json:{active:false}})}
      if(req.method()==='POST'){const hook={...req.postDataJSON(),id:'hook-1',active:true};hooks.push(hook);return route.fulfill({status:201,json:hook})}
      return route.fulfill({json:{items:hooks,next_cursor:null}})
    }
    return route.fulfill({status:404,json:{detail:'Not found'}})
  })
  await page.goto('settings?key='+key)
  await expect(page.getByRole('heading',{name:'Settings',exact:true})).toBeVisible()
}
async function add(page:Page) {
  await page.getByLabel('Webhook URL').fill('https://events.example.org/jm')
  await page.getByLabel('OVERRIDE',{exact:true}).check()
  await page.getByRole('button',{name:'Add webhook'}).click()
  await expect(page.getByText('https://events.example.org/jm',{exact:true})).toBeVisible()
}
test('current key is masked, role visible and unavailable rotation hidden',async({page})=>{
  await settings(page);await expect(page.getByText('****…1234')).toBeVisible()
  await expect(page.getByText('owner',{exact:true})).toBeVisible()
  await expect(page.locator('main')).not.toContainText('test-settings-1234')
  await expect(page.getByRole('button',{name:'Rotate Key'})).toHaveCount(0)
})
test('meter, thirty observed days and plan',async({page})=>{
  await settings(page);await expect(page.getByRole('progressbar',{name:'Decisions this month'})).toHaveAttribute('value','1840')
  await expect(page.locator('.adm-plan')).toHaveText('pro')
  await expect(page.locator('figure svg rect')).toHaveCount(30)
})
test('space quota, dates, decisions and gates',async({page})=>{
  await settings(page);await expect(page.getByText('2 / 5 spaces')).toBeVisible()
  await expect(page.getByLabel('Gate OPEN')).toHaveCount(2);await expect(page.getByText(/2026-01-01/)).toBeVisible()
})
test('unsupported webhooks are hidden',async({page})=>{
  await settings(page,false);await expect(page.getByRole('heading',{name:'Webhook configuration'})).toBeHidden()
})
test('guides expand and collapse',async({page})=>{
  await settings(page);await page.getByText('Python SDK',{exact:true}).click()
  await expect(page.getByText('pip install graph-attention-engine[hosted]',{exact:true})).toBeVisible()
  await page.getByText('Python SDK',{exact:true}).click()
  await expect(page.getByText('pip install graph-attention-engine[hosted]',{exact:true})).toBeHidden()
})
test('copy key uses the clipboard',async({page})=>{
  await page.addInitScript(()=>Object.defineProperty(navigator,'clipboard',{value:{writeText:(s:string)=>{document.body.dataset.copied=s;return Promise.resolve()}}}))
  await settings(page);await page.getByRole('button',{name:'Copy API key'}).click()
  await expect(page.locator('body')).toHaveAttribute('data-copied','test-settings-1234')
})
test('clipboard failure selects text for manual copy',async({page})=>{
  await page.addInitScript(()=>Object.defineProperty(navigator,'clipboard',{value:{writeText:()=>Promise.reject(Error('Denied'))}}))
  await settings(page);await page.getByRole('button',{name:'Copy API key'}).click()
  const field=page.getByLabel('Copy the selected text')
  await expect(field).toBeFocused();expect(await field.evaluate((e:HTMLInputElement)=>e.selectionEnd! - e.selectionStart!)).toBe(18)
})
test('delete requires confirmation and refreshes the list',async({page})=>{
  await settings(page);await page.getByRole('button',{name:'Delete space'}).first().click()
  await page.getByRole('button',{name:'Cancel'}).click()
  await page.getByRole('button',{name:'Delete space'}).first().click()
  await page.getByRole('dialog').getByRole('button',{name:'Confirm'}).click()
  await expect(page.locator('main').getByRole('link',{name:'Claims review'})).toHaveCount(0)
  await expect(page.getByText('1 / 5 spaces')).toBeVisible()
})
test('add and test a webhook',async({page})=>{
  await settings(page);await add(page);await page.getByRole('button',{name:'Test webhook'}).click()
  await expect(page.getByText('Test delivery returned HTTP 204')).toBeVisible()
})
test('delete webhook removes the subscription',async({page})=>{
  await settings(page);await add(page);await page.getByRole('button',{name:'Delete webhook'}).click()
  await expect(page.getByText('No active webhooks')).toBeVisible()
})
test('upgrade opens pricing in a new tab',async({page,context})=>{
  await context.route('**/jm/pricing',r=>r.fulfill({body:'Pricing'}));await settings(page)
  const next=context.waitForEvent('page')
  await page.getByRole('link',{name:'Upgrade'}).click();await expect(await next).toHaveURL(/\/jm\/pricing$/)
})
test('return to dashboard',async({page})=>{
  await settings(page);await page.getByRole('navigation',{name:'Main navigation'}).getByRole('link',{name:'Dashboard'}).click()
  await expect(page).toHaveURL(/\/jm\/brain\/?$/)
})
for(const width of [375,1440])test('settings screenshot and layout '+width,async({page})=>{
  await page.setViewportSize({width,height:900});await settings(page);await expect(page.getByLabel('Webhook URL')).toBeVisible()
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
  await mkdir('artifacts/admin',{recursive:true});await page.screenshot({path:'artifacts/admin/settings-'+width+'.png',fullPage:true})
})
