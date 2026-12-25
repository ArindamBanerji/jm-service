import { expect, test, type Page } from '@playwright/test';

const url = 'http://127.0.0.1:8888/cdk_demo.html';
async function tab(page: Page, name: string) {
  await page.getByRole('tab', {name, exact: true}).click();
}
async function day(page: Page, value: number) {
  await page.locator('#day').fill(String(value));
}
test.beforeEach(async ({page}) => {
  await page.goto(url, {waitUntil:'domcontentloaded'});
  await expect(page.getByRole('tab')).toHaveCount(5);
});

test('test_demo_loads', async ({page}) => {
  await expect(page.getByRole('tab')).toHaveCount(5);
  await expect(page.getByRole('status')).toContainText('Offline');
  await page.getByText('Use demo data', {exact:true}).click();
  await expect(page.getByRole('status')).toContainText('Seed 42');
});
test('test_tab1_appointments_render', async ({page}) => {
  await expect(page.locator('details .badge')).toHaveCount(18);
  for (const risk of ['AT RISK','WILL SHOW','LIKELY NO-SHOW']) {
    await expect(page.locator('.badge').filter({hasText:risk}).first()).toBeVisible();
  }
  await page.locator('summary').first().click();
  await expect(page.locator('details[open] meter')).toHaveCount(6);
});
test('test_tab2_customer_profile', async ({page}) => {
  await page.locator('summary').nth(2).click();
  await page.locator('details[open] button').click();
  await expect(page.locator('select')).toHaveValue('2');
  await expect(page.locator('ol li')).toHaveCount(5);
  await expect(page.locator('meter')).toHaveCount(6);
  await expect(page.locator('#memory')).toContainText('κ weight');
  await expect(page.locator('#panel button')).toHaveCount(3);
});
test('test_tab3_verify_flow', async ({page}) => {
  await tab(page,'End of Day Verification');
  await expect(page.locator('.row')).toHaveCount(42);
  await page.locator('.row button').first().click();
  await page.locator('[data-commit]').click();
  await expect(page.locator('#receipt')).toContainText('verified 80 → 81');
  await expect(page.locator('#receipt')).toContainText('Outcome accuracy');
  await expect(page.locator('#receipt')).toContainText('centroid');
  await tab(page,'Customer Profile');
  await tab(page,'End of Day Verification');
  await expect(page.locator('.row button')).toHaveCount(41);
});
test('test_verification_opens_category', async ({page}) => {
  await tab(page,'End of Day Verification');
  await page.locator('[data-review="5"]').click();
  await page.locator('[data-commit]').click();
  await expect(page.locator('#receipt')).toContainText('CLOSED → OPEN');
  await tab(page,"Today's Appointments");
  await expect(page.locator('summary').nth(5)).toContainText('Gate OPEN');
});
test('test_tab4_fleet_5_rooftops', async ({page}) => {
  await tab(page,'Rooftop Dashboard');
  await expect(page.locator('.store')).toHaveCount(5);
  await page.getByRole('button',{name:/Toyota Valley/}).click();
  await expect(page.locator('#panel svg')).toHaveAccessibleName(/79 percent/);
});
test('test_tab4_new_rooftop_seeded', async ({page}) => {
  await tab(page,'Rooftop Dashboard');
  const store = page.getByRole('button',{name:/BMW Bayshore/});
  await expect(store).toContainText('Starting from group expertise');
  await store.click();
  await expect(page.locator('#panel h3')).toContainText('BMW Bayshore');
  await expect(page.locator('#panel svg')).toHaveCount(0);
});
test('test_tab5_recall_day_slider', async ({page}) => {
  await tab(page,'Recall Scenario');
  await day(page,7);
  await expect(page.locator('.flash')).toContainText('PSI detected population shift');
  await day(page,22);
  await expect(page.locator('.track b').filter({hasText:'OPEN'})).toHaveCount(6);
  await expect(page.locator('#timeline')).toContainText('accuracy 78%');
});
test('test_tab5_gate_closes_day11', async ({page}) => {
  await tab(page,'Recall Scenario');
  await day(page,10);
  await expect(page.locator('.closed')).toHaveCount(0);
  await day(page,11);
  await expect(page.locator('.closed')).toHaveCount(1);
  await expect(page.locator('.track b').filter({hasText:'CLOSED'})).toHaveText('Recall · CLOSED');
});
async function completeTour(page: Page) {
  await page.locator('#start').click();
  for(let i=0;i<6;i++){
    await expect(page.locator('#tip')).toContainText('Step '+(i+1)+' of 6');
    await expect(page.getByRole('tab',{selected:true})).toHaveAttribute('id','tab-'+Math.max(0,i-1));
    if(i===3) await expect(page.locator('#receipt')).toContainText('Outcome accuracy');
    if(i===5) await expect(page.locator('#day')).not.toHaveValue('1');
    await page.locator('#next').click();
  }
  await expect(page.locator('#guide')).toBeHidden();
}
test('test_tour_completes_6_stops', async ({page})=>completeTour(page));
test('test_tour_survives_tab_switch_and_skips',async ({page})=>{
  await page.locator('#start').click();
  await page.locator('#next').click();
  await tab(page,'Recall Scenario');
  await expect(page.locator('#tip')).toContainText('Step 2');
  await page.locator('#skip').click();
  await expect(page.locator('#guide')).toBeHidden();
});
test('test_nav_links_present',async ({page})=>{
  const links=page.getByRole('navigation').getByRole('link');
  await expect(links).toHaveCount(4);
  await expect(links.nth(0)).toHaveAttribute('aria-current','page');
  await expect(links.nth(1)).toHaveAttribute('href',/\/brain_demo\.html$/);
  await expect(links.nth(2)).toHaveAttribute('href',/\/expert\.html$/);
  await expect(links.nth(3)).toHaveAttribute('href','https://dlj.dakshineshwari.net/jm/brain/');
});
test.describe('mobile',()=>{
  test.use({viewport:{width:375,height:812},colorScheme:'dark'});
  test('test_mobile_loads',async ({page})=>{
    await expect(page.locator('h1')).toBeVisible();
    await expect(page.locator('body')).toHaveCSS('background-color','rgb(16, 29, 24)');
  });
  test('test_mobile_tabs_scrollable',async ({page})=>{
    expect(await page.locator('#tabs').evaluate(e=>e.scrollWidth>e.clientWidth)).toBe(true);
    const requests:string[]=[];
    page.on('request',req=>requests.push(req.url()));
    for(const button of await page.getByRole('tab').all()){
      await button.click();
      await expect(page.locator('#panel h2')).toBeVisible();
      expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(375);
    }
    expect(requests).toEqual([]);
  });
  test('test_mobile_tour_works',async ({page})=>completeTour(page));
});
