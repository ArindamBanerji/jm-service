import { test as base, expect as standardExpect, type Page } from '@playwright/test'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { createInterface } from 'node:readline'
import { mkdir } from 'node:fs/promises'
import path from 'node:path'

const expect = standardExpect.configure({ timeout: 20_000 })
type Seed = Record<
  'origin' | 'sid' | 'key' | 'scan' | 'cold' | 'control' | 'receipt' | 'primary' | 'action',
  string
>
type QueuedSeed = {origin:string; sid:string; key:string; source:Record<string,unknown>}
async function host<T>(script:string, use:(seed:T)=>Promise<void>) {
    const child = spawn('python', ['-u', script], {
      cwd: path.resolve('..'),
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    })
    const exited = once(child, 'exit')
    const lines = createInterface({ input: child.stdout })
    let diagnostics = ''
    child.stderr.on('data', (d) => {
      diagnostics = (diagnostics + String(d)).slice(-1500)
    })
    try {
      let seed: T | undefined
      for await (const line of lines) {
        if (line.startsWith('{"origin":')) {
          seed = JSON.parse(line)
          break
        }
      }
      if (!seed) throw Error('Local pilot did not start: ' + diagnostics)
      await use(seed)
    } finally {
      lines.close()
      if (child.exitCode === null && child.stdin.writable) child.stdin.end()
      await exited
    }
}
const test = base.extend<{pilot:Seed; queuedPilot:QueuedSeed}>({
  pilot: async ({},use)=>host<Seed>('experiments/je-demo/tests/expertise_host.py',use),
  queuedPilot: async ({},use)=>host<QueuedSeed>('hosted/tests/expertise_browser_host.py',use),
})
test.setTimeout(120_000)
async function open(page: Page, p: Seed, theme = 'light') {
  await page.addInitScript(
    ({ key, theme }) => {
      localStorage.setItem('jm.brain.apiKey', key)
      localStorage.setItem('jm.brain.theme', theme)
    },
    { key: p.key, theme }
  )
  await page.goto(p.origin + '/jm/brain/spaces/' + p.sid + '/expert')
  await expect(page.getByRole('heading', { name: 'Hint review queue' })).toBeVisible()
}
const queue = (page: Page) => page.getByRole('region', { name: 'Hint review queue' })
async function preview(page: Page, p: Seed) {
  await page.getByText('Open owner scan preview').click()
  await page.getByLabel('Scan ID', { exact: true }).fill(p.scan)
  await page.getByRole('button', { name: 'Open preview', exact: true }).click()
}

test('test_source_badge_distinguishes_review_origin', async ({ page, pilot }) => {
  await open(page, pilot)
  await expect(queue(page).getByText('Advisory — from Case note')).toBeVisible()
  await expect(page.getByText('Primary recommendation', { exact: true }).first()).toBeVisible()
  await expect(queue(page).getByText(/Extraction confidence 0.92/)).toBeVisible()
})
test('test_preview_reports_established_skips', async ({ page, pilot }) => {
  await open(page, pilot)
  await preview(page, pilot)
  await expect(page.getByText(/established.*1.*0 ingested/)).toBeVisible()
})
test('test_selecting_candidate_issues_pending_receipt', async ({ page, pilot }) => {
  await open(page, pilot)
  await preview(page, pilot)
  await page.getByRole('button', { name: 'Issue hint for segment 3' }).click()
  await expect(queue(page).getByText('pending', { exact: true })).toHaveCount(2)
})
test('test_defer_does_not_post_outcome', async ({ page, pilot }) => {
  await open(page, pilot)
  const posts: string[] = []
  page.on('request', (r) => {
    if (r.method() === 'POST') posts.push(r.url())
  })
  await page.getByRole('button', { name: 'Review observed outcome' }).click()
  await page.getByRole('button', { name: 'Defer review' }).click()
  await expect(page.getByText(/Review deferred/)).toBeVisible()
  expect(posts).toEqual([])
})
test('test_outcome_review_refreshes_hints', async ({ page, pilot }) => {
  await open(page, pilot)
  const primary = page.getByRole('article', { name: 'control-case' }).locator('.recommendation')
  const control = await primary.innerText()
  await page.getByRole('button', { name: 'Review observed outcome' }).click()
  await page.getByLabel('Observed action').selectOption('Review')
  await page.getByLabel('Outcome evidence ID').fill('disposition-one')
  await page.getByLabel(/Observation time/).fill(new Date().toISOString())
  await page.getByRole('button', { name: 'Record observed outcome' }).click()
  await expect(page.getByText('No pending hints.')).toBeVisible()
  expect(await primary.innerText()).toBe(control)
  await expect(
    page.getByRole('region', { name: 'Reviewed advisory hints' }).getByText(/Advisory weight 0.20/)
  ).toBeVisible()
})
test('test_graduation_removes_active_suggestion', async ({ page, pilot }) => {
  await open(page, pilot)
  await page.getByRole('button', { name: 'Review observed outcome' }).click()
  const res = await page.request.post(pilot.origin + '/jm/v1/spaces/' + pilot.sid + '/verify', {
    headers: { 'X-API-Key': pilot.key },
    data: {
      receipt_id: pilot.primary,
      evidence_id: 'final-primary',
      executed_action: pilot.action,
      observed_at: new Date().toISOString(),
    },
  })
  expect(res.ok()).toBeTruthy()
  await page.getByRole('button', { name: 'Refresh expertise' }).click()
  await expect(page.getByText('Established — advisory no longer active')).toBeVisible()
  await expect(page.getByText('No pending hints.')).toBeVisible()
})
test('test_stale_preview_offers_rescan', async ({ page, pilot }) => {
  await open(page, pilot)
  await preview(page, pilot)
  const res = await page.request.patch(pilot.origin + '/jm/v1/entities/' + pilot.cold, {
    headers: { 'X-API-Key': pilot.key },
    data: { state: { risk: 0.2 } },
  })
  expect(res.ok()).toBeTruthy()
  await page.getByRole('button', { name: 'Issue hint for segment 3' }).click()
  await expect(page.getByText('Rescan the source and open its new scan ID.')).toBeVisible()
})
test('test_mobile_keyboard_review_is_usable', async ({ page, pilot }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await open(page, pilot)
  const button = page.getByRole('button', { name: 'Review observed outcome' })
  await button.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByLabel('Observed action')).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(page.getByLabel('Outcome evidence ID')).toBeFocused()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375)
})
test('legacy theme preference preserves light appearance and provenance labels', async ({ page, pilot }) => {
  await open(page, pilot, 'dark')
  await expect(queue(page).getByText('Advisory — from Case note')).toBeVisible()
  await expect(page.locator('html')).toHaveCSS('color-scheme', 'light')
})
test('capture the expert workspace', async ({ page, pilot }) => {
  const dir = path.resolve('artifacts/screenshots/expertise')
  await mkdir(dir, { recursive: true })
  const base=pilot.origin+'/jm/v1/spaces/'+pilot.sid
  const headers={'X-API-Key':pilot.key}
  const preview=await (await page.request.get(base+'/expertise/scans/'+pilot.scan,{headers})).json()
  const issued=await page.request.post(base+'/expertise/ingest',{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},
    data:{scan_id:pilot.scan,candidate_id:preview.items[2].candidate_id}})
  expect(issued.ok()).toBeTruthy()
  const hint=await issued.json()
  const reviewed=await page.request.post(base+'/verify',{headers,data:{receipt_id:hint.receipt_id,
    executed_action:hint.score.action,evidence_id:'recorded-disposition',observed_at:new Date().toISOString()}})
  expect(reviewed.ok()).toBeTruthy()
  for (const theme of ['light', 'dark'])
    for (const width of [375, 768, 1440]) {
      await page.setViewportSize({ width, height: 900 })
      await open(page, pilot, theme)
      await expect(queue(page).getByText(/Extraction confidence/)).toBeVisible()
      await expect(page.getByRole('region',{name:'Reviewed advisory hints'}).getByText(/Advisory weight/)).toBeVisible()
      await page.screenshot({
        path: path.join(dir, `expert_${width}_${theme}.jpg`),
        fullPage: true,
        type: 'jpeg',
        quality: 85,
      })
    }
})


test('test_pw_expertise_panel_shows_hint_provenance', async ({page, pilot}) => {
  await open(page, pilot)
  const hint = queue(page).getByRole('article')
  await expect(hint).toHaveCount(1)
  await expect(hint).toContainText('Advisory — from Case note')
  await expect(hint).toContainText('Extraction confidence 0.92')
  await expect(hint).toContainText('Advisory weight 0.20')
  const primary = page.getByRole('article', {name:'control-case'}).locator('.recommendation')
  await expect(primary).toBeVisible()
  await expect(primary).toContainText('Primary recommendation')
  expect(await primary.evaluate(el => !!(el.compareDocumentPosition(document.querySelector('.hint-receipt')!) &
    Node.DOCUMENT_POSITION_FOLLOWING))).toBeTruthy()
})

test('test_pw_graduated_entity_hides_hints', async ({page,pilot}) => {
  await open(page,pilot)
  const base = pilot.origin+'/jm/v1/spaces/'+pilot.sid
  const headers = {'X-API-Key':pilot.key}
  const before = await page.request.get(base+'/expertise/hints',{headers})
  expect((await before.json()).items.map((h:{receipt_id:string})=>h.receipt_id)).toContain(pilot.receipt)
  const outcome = await page.request.post(base+'/verify',{headers,data:{receipt_id:pilot.primary,
    executed_action:pilot.action, evidence_id:'graduating-outcome', observed_at:new Date().toISOString()}})
  expect(outcome.ok()).toBeTruthy()
  const eligibility = await page.request.get(base+'/expertise/eligibility/'+pilot.cold,{headers})
  expect((await eligibility.json()).graduated).toBe(true)
  const historical = await page.request.get(base+'/expertise/scans/'+pilot.scan,{headers})
  const first = (await historical.json()).items[0]
  expect(first.actionable).toBe(false)
  const replay = await page.request.post(base+'/expertise/ingest',{
    headers:{...headers,'Idempotency-Key':crypto.randomUUID()},
    data:{scan_id:pilot.scan,candidate_id:first.candidate_id},
  })
  expect(replay.status()).toBe(409)
  expect((await replay.json()).detail).toMatchObject({reason:'graduated',actionable:false,receipt_id:pilot.receipt})
  await page.getByRole('button',{name:'Refresh expertise'}).click()
  await expect(queue(page)).toContainText('No pending hints.')
  await expect(queue(page).getByRole('article')).toHaveCount(0)
  await expect(page.getByRole('article',{name:'control-case'})).toBeVisible()
})

async function demo(page:Page, p:{origin:string}) {
  await page.route(p.origin+'/du34/brain_demo.html',async route=>{
    const html=await route.fetch()
    await route.fulfill({response:html,body:(await html.text()).replace('<head>',
      '<head><meta name="jm-api-base" content="'+p.origin+'/jm/v1">')})
  })
  await page.goto(p.origin+'/du34/brain_demo.html')
}

test('test_pw_scan_status_polling', async ({page,queuedPilot:pilot})=>{
  await demo(page,pilot)
  await page.getByLabel('JM API key').fill(pilot.key)
  await page.getByRole('button',{name:'Connect',exact:true}).click()
  await expect(page.locator('#space-card')).toBeVisible()
  await page.getByRole('button',{name:'Expertise Scavenging',exact:true}).click()
  await page.getByText('Scan an enrolled source',{exact:true}).click()
  const api=pilot.origin+'/jm/v1/spaces/'+pilot.sid+'/expertise'
  const statuses:string[]=[]
  page.on('response',async response=>{
    if(response.ok() && (response.url()===api+'/scan' || (response.url().startsWith(api+'/scans/') && response.url().endsWith('/status'))))
      statuses.push((await response.json()).status)
  })
  await page.getByLabel('Scan request (JSON)').fill(JSON.stringify(pilot.source))
  await page.getByRole('button',{name:'Submit live scan'}).click()
  for(const status of ['queued','running','done']) await expect(page.locator('#xs-progress')).toContainText('Scan '+status)
  await expect(page.getByRole('list',{name:'Scan candidates'})).toContainText('Segment 1 · eligible')
  const transitions = statuses.filter((status, i) => i === 0 || status !== statuses[i - 1])
  expect(transitions).toEqual(['queued', 'running', 'done'])
  // Simulate loss of connectivity on a new request, then retry the same envelope.
  // The retry reads the durable result under the original key.
  const form=page.getByLabel('Scan request (JSON)')
  await form.fill(JSON.stringify({...pilot.source,source_version:2}))
  const pollRoute=api+'/scans/*/status'
  await page.route(pollRoute, route=>route.fulfill({status:503,json:{detail:'Temporarily unavailable'}}))
  await page.getByRole('button',{name:'Submit live scan'}).click()
  await expect(page.locator('#xs-progress')).toHaveText('Unable to read scan status (503).')
  await expect(page.getByRole('list',{name:'Scan candidates'}).locator('li')).toHaveCount(0)
  await page.unroute(pollRoute)
  await page.getByRole('button',{name:'Submit live scan'}).click()
  await expect(page.locator('#xs-progress')).toContainText('Scan done.')

})

test('test_pw_demo_expertise_tab_walkthrough',async ({page,pilot})=>{
  await demo(page,pilot)
  await page.getByRole('button',{name:'Expertise Scavenging',exact:true}).click()
  const stage=page.locator('#xs-stage')
  for(const [action, result] of [
    ['Run dry scan','Zero ingested'], ['Select eligible candidate','Pending human review'],
    ['Defer review','Review deferred'], ['Resume review','Pending human review'],
    ['Review case disposition','CD-004'], ['Record observed outcome','Learned: false'],
    ['Verify fifth primary outcome','Established — advisory no longer active'],
  ]) {
    await page.getByRole('button',{name:action,exact:true}).click()
    await expect(stage).toContainText(result)
    await expect(page.locator('#xs-control')).toHaveText('Standard review')
  }
})
