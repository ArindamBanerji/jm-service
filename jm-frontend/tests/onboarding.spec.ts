import { expect, test, type Page } from '@playwright/test'
import { spawn, type ChildProcess } from 'node:child_process'
import { resolve } from 'node:path'
import { mkdir } from 'node:fs/promises'

// These tests relay to an isolated hosted app. All creates, scores, receipts
// and verifications come from JM; each test starts with an empty tenant.
let service:ChildProcess, origin:string
test.beforeAll(async()=>{
  test.setTimeout(60000)
  const program = [
    'import socket, uvicorn',
    'from jm_hosted.main import create_app',
    'app = create_app(in_memory=True)',
    'app.state.settings.jm_rate_limit_exempt_keys.add("demo-owner-a")',
    's = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1], flush=True)',
    'uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False)).run(sockets=[s])',
  ].join('\n')
  service = spawn('python',['-u','-c',program],{cwd:resolve('../hosted'),windowsHide:true,
    env:{...process.env,JM_ENV:'development',DATABASE_URL:'',JM_SANDBOX_EVIDENCE_FILE:''},stdio:['ignore','pipe','pipe']})
  let logs=''
  service.stderr!.on('data',s=>{logs=(logs+s).slice(-2000)})
  const port=await new Promise<string>((ok,fail)=>{
    service.once('error',fail);service.once('exit',()=>fail(Error('Test API exited: '+logs)))
    service.stdout!.on('data',s=>{const match=String(s).match(/^([0-9]+)\s*$/m);if(match)ok(match[1])})
  })
  origin='http://127.0.0.1:'+port
})
test.afterEach(async({page})=>{ await page.unrouteAll({behavior:'wait'}) })
test.afterAll(()=>{service?.kill()})
const auth={'X-API-Key':'demo-owner-a'}
test.beforeEach(async({page,request})=>{
  await expect.poll(async()=>{try{return (await request.get(origin+'/v1/spaces',{headers:auth})).status()}catch{return 0}}, {timeout: 30000}).toBe(200)
  const all=await (await request.get(origin+'/v1/spaces',{headers:auth})).json()
  for(const s of all.items) await request.delete(origin+'/v1/spaces/'+s.id,{headers:auth})
  await page.route('**/jm/v1/**',async route=>{
    const url=new URL(route.request().url())
    const response=await route.fetch({url:origin+url.pathname.replace('/jm/v1','/v1')+url.search})
    await route.fulfill({response})
  })
  await page.goto('./?key=demo-owner-a')
  await page.getByRole('link',{name:'Create space',exact:true}).click()
  await expect(page).toHaveURL(/onboarding/)
})
async function template(page:Page) {
  await page.getByRole('button',{name:'Get Started'}).click()
  await page.getByLabel('Space name').fill('Claims desk')
}
async function create(page:Page) {
  await template(page)
  await page.getByRole('button',{name:'Create Space'}).click()
  await expect(page.getByRole('heading',{name:'Score a decision'})).toBeVisible()
}
test('welcome explains the three capabilities',async({page})=>{
  await expect(page.locator('.adm-values li')).toHaveCount(3)
  await expect(page.getByText('Transfer expertise across teams')).toBeVisible()
})
test('four domain templates and custom axes',async({page})=>{
  await template(page)
  await expect(page.getByLabel('Template').locator('option')).toHaveText(['Insurance Claims','Invoice Matching','Security Triage','Field Service','Custom'])
  await page.getByLabel('Template').selectOption('Invoice Matching')
  await expect(page.getByText(/Amount match/)).toBeVisible()
})
test('sliders send the selected factors',async({page})=>{
  await create(page)
  const slider=page.getByRole('slider').first()
  await slider.focus();await slider.press('End')
  const sent=page.waitForRequest(req=>req.url().endsWith('/score'))
  await page.getByRole('button',{name:'Score',exact:true}).click()
  expect((await sent).postDataJSON().factors.claim_amount).toBe(1)
  await expect(page.getByLabel('Tier SHADOW')).toBeVisible()
})
test('score result reports actual tier and distances',async({page})=>{
  await create(page);await page.getByRole('button',{name:'Score',exact:true}).click()
  await expect(page.getByLabel('Tier SHADOW')).toBeVisible()
  await expect(page.getByText(/^Distance /)).toHaveCount(2)
  await expect(page.getByRole('complementary',{name:'Entity memory provenance'})).toHaveCount(0)
})
test('full wizard records a real verified receipt and navigates to dashboard',async({page,request})=>{
  await create(page);await page.getByRole('button',{name:'Score',exact:true}).click()
  await page.getByRole('button',{name:'Continue to verification'}).click()
  await page.getByLabel('What actually happened?').selectOption('approve')
  await page.getByRole('button',{name:'Verify',exact:true}).click()
  await expect(page.getByRole('heading',{name:'CONFIRM'})).toBeVisible()
  await expect(page.getByText(/^Learned: (true|false)/)).toBeVisible()
  await page.getByRole('button',{name:'Finish setup'}).click()
  await expect(page.getByText('****…er-a')).toBeVisible()
  const list=await (await request.get(origin+'/v1/spaces',{headers:auth})).json()
  const rollup=await (await request.get(origin+'/v1/spaces/'+list.items[0].id+'/dashboard/overview',{headers:auth})).json()
  expect(rollup.verified).toBe(1)
  await page.locator('main').getByRole('link',{name:'Dashboard',exact:true}).click()
  await expect(page).toHaveURL(/\/jm\/brain\/?$/)
  await expect(page.locator('main').getByRole('link',{name:'Claims desk',exact:true}).first()).toBeVisible()
})
test('custom axes enforce minimums and support removal',async({page})=>{
  await template(page);await page.getByLabel('Template').selectOption('Custom')
  for (const [axis,names] of [['category',['receipts']],['action',['accept','hold']],['factor',['cost','urgency','delay']]] as const){
    for (const name of names){await page.getByLabel('New '+axis).fill(name);await page.getByRole('button',{name:'Add '+axis,exact:true}).click()}
  }
  await page.getByRole('button',{name:'Remove factor delay'}).click()
  await expect(page.getByRole('button',{name:'Create Space'})).toBeDisabled()
  await page.getByLabel('New factor').fill('delay');await page.getByLabel('New factor').press('Enter')
  await page.getByRole('button',{name:'Create Space'}).click();await expect(page.getByRole('slider')).toHaveCount(3)
})
test('skip completes setup without issuing a decision',async({page,request})=>{
  await create(page);await page.getByRole('button',{name:'Skip for now'}).click()
  await expect(page.getByRole('heading',{name:'Your Enterprise Brain is set up'})).toBeVisible()
  const s=(await (await request.get(origin+'/v1/spaces',{headers:auth})).json()).items[0]
  const d=await (await request.get(origin+'/v1/spaces/'+s.id+'/dashboard/overview',{headers:auth})).json()
  expect(d.total_decisions).toBe(0)
})
test('back after creating reuses the same space',async({page})=>{
  await create(page);await page.getByRole('button',{name:'Back'}).click()
  await expect(page.getByLabel('Space name')).toBeDisabled()
  await page.getByRole('button',{name:'Continue',exact:true}).click();await expect(page.getByRole('slider')).toHaveCount(3)
})
test('verification can be skipped and revisited',async({page})=>{
  await create(page);await page.getByRole('button',{name:'Score',exact:true}).click()
  await page.getByRole('button',{name:'Continue to verification'}).click()
  await page.getByRole('button',{name:'Skip for now'}).click();await page.getByRole('button',{name:'Back'}).click()
  await expect(page.getByLabel('What actually happened?')).toBeVisible()
})
for (const width of [375,1440]) test('onboarding layout and screenshot '+width,async({page})=>{
  await page.setViewportSize({width,height:900});await template(page)
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
  if(width===375)await expect(page.locator('.adm-stepper li:visible')).toHaveCount(1)
  await mkdir('artifacts/admin',{recursive:true})
  await page.screenshot({path:'artifacts/admin/onboarding-'+width+'.png',fullPage:true})
})
