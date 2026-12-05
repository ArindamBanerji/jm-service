/**
 * Record DLJ product footage for video scenes 2, 3, and 4.
 *
 * Usage (PowerShell):
 *   $env:DLJ_API_KEY = "..."
 *   $env:DLJ_PROJECT = "72b47c45-6468-4918-813a-5d7edb9f32c3"
 *   node e2e/dlj_video_capture.js
 *
 * Selector contract, verified from frontend/src on 2026-12-01:
 *   ScoredQueue: .table tbody tr; each row has link "Review →".
 *   ReviewCard:  heading "Factor signals", .factor bars, comboboxes
 *                "Known outcome" and "Override action", button "Override (O)".
 *   Dashboard:   headings "Autonomy ladder" and "Compounding accuracy";
 *                TierBadge renders .tier and .tier-green/.tier-amber/.tier-red;
 *                SLABadge exposes role=status with a "Quality SLA" name.
 *
 * The review form submits directly from Override (O). There is no separate
 * confirmation dialog in the current frontend.
 */

'use strict';

const fs = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('@playwright/test');

const BASE_URL = 'https://dlj.dakshineshwari.net';
const API_KEY = process.env.DLJ_API_KEY;
const PROJECT_ID = process.env.DLJ_PROJECT;
const VIEWPORT = { width: 1920, height: 1080 };
const SLOW_MO = 150;
const PAUSE = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));

const SELECTORS = Object.freeze({
  queueRows: '.table tbody tr',
  factorBars: '.factor',
  greenTiers: '.tier-green',
  amberTiers: '.tier-amber',
  redTiers: '.tier-red',
  qualitySla: '.sla-badge',
});

function output(name) {
  return path.resolve(process.cwd(), name);
}

async function apiJson(apiPath) {
  let response;
  try {
    response = await fetch(`${BASE_URL}${apiPath}`, {
      headers: { 'X-Api-Key': API_KEY, Accept: 'application/json' },
      redirect: 'manual',
      signal: AbortSignal.timeout(30_000),
    });
  } catch (error) {
    throw new Error(`GET ${apiPath} failed before an HTTP response: ${error.message}`);
  }
  const raw = await response.text();
  let body;
  try {
    body = raw ? JSON.parse(raw) : null;
  } catch {
    body = raw;
  }
  if (!response.ok) {
    throw new Error(`GET ${apiPath} failed: HTTP ${response.status}\n${typeof body === 'string' ? body : JSON.stringify(body)}`);
  }
  return { body, headers: response.headers };
}

async function getProjectIdentity() {
  const { body } = await apiJson(`/v1/projects/${encodeURIComponent(PROJECT_ID)}`);
  if (!body || typeof body.public_domain_id !== 'string' || !body.public_domain_id) {
    throw new Error('Project response did not contain public_domain_id');
  }
  return body;
}

async function preflight(project) {
  const encoded = encodeURIComponent(PROJECT_ID);
  const [nextBatch, autonomy, overview] = await Promise.all([
    apiJson(`/v1/projects/${encoded}/next-batch?n=1&offset=0`).catch((error) => ({ error })),
    apiJson(`/v1/projects/${encoded}/autonomy`).catch((error) => ({ error })),
    apiJson(`/v1/projects/${encoded}/dashboard/overview`).catch((error) => ({ error })),
  ]);

  const nextItems = nextBatch.body?.items;
  const categories = autonomy.body?.categories;
  console.log('\n--- PRE-FLIGHT CHECKLIST ---');
  console.log(`Target: ${BASE_URL}`);
  console.log(`Project: ${PROJECT_ID} (${project.public_domain_id})`);
  console.log(`Pending smart-queue item available: ${Array.isArray(nextItems) && nextItems.length > 0 ? 'YES' : 'NO / UNKNOWN'}`);
  console.log(`Dashboard verified labels: ${overview.body?.total_verified ?? 'unknown'}`);
  console.log(`Compounding points: ${overview.body?.compounding_curve?.length ?? 'unknown'}`);
  if (Array.isArray(categories)) {
    for (const category of categories) {
      console.log(`  ${category.category}: ${String(category.tier).toUpperCase()} · ${category.verified_count} verified · ${category.accuracy === null ? '—' : `${(category.accuracy * 100).toFixed(1)}%`}`);
    }
  } else {
    console.log('Autonomy status could not be read.');
  }
  if (nextBatch.error) console.log(`Queue preflight warning: ${nextBatch.error.message}`);
  if (autonomy.error) console.log(`Autonomy preflight warning: ${autonomy.error.message}`);
  if (overview.error) console.log(`Dashboard preflight warning: ${overview.error.message}`);
  console.log('Verify before recording:');
  console.log('  1. At least two unverified queue rows exist (Scenes 2 and 3 consume one each).');
  console.log('  2. Smart Queue is available, so Learning value is visible.');
  console.log('  3. All three categories currently show GREEN for the governance shot.');
  console.log('  4. The project factor schema has the bars you intend to show. The UI renders one bar per stored factor.');
}

async function waitForEnter(message) {
  console.log(`\n${message}`);
  if (!process.stdin.isTTY) {
    console.log('Non-interactive terminal detected; continuing without an Enter keypress.');
    return;
  }
  process.stdin.resume();
  await new Promise((resolve) => process.stdin.once('data', resolve));
}

async function makeSceneContext(browser, publicDomainId) {
  const context = await browser.newContext({
    viewport: VIEWPORT,
    screen: VIEWPORT,
    storageState: { cookies: [], origins: [{ origin: new URL(BASE_URL).origin, localStorage: [
      { name: 'rgi-api-key', value: API_KEY }, { name: 'rgi-domain', value: publicDomainId },
      { name: 'dlj-theme', value: 'light' },
    ] }] },
    recordVideo: { dir: process.cwd(), size: VIEWPORT },
  });
  const page = await context.newPage();
  return { context, page, video: page.video() };
}

async function recordScene(browser, project, sceneNumber, capture) {
  const session = await makeSceneContext(browser, project.public_domain_id);
  let failure;
  try {
    await capture(session.page);
  } catch (error) {
    failure = error;
    console.error(`Scene ${sceneNumber} failed: ${error.message}`);
  } finally {
    await session.context.close();
    if (session.video) {
      const destination = output(`dlj_capture_scene${sceneNumber}.webm`);
      await fs.rm(destination, { force: true });
      await session.video.saveAs(destination);
      await session.video.delete();
      console.log(`Scene ${sceneNumber} video: ${destination}`);
    }
  }
  if (failure) throw failure;
}

async function gotoRoute(page, route, heading) {
  await page.goto(`${BASE_URL}/#${route}`, { waitUntil: 'domcontentloaded', timeout: 30_000 });
  await page.getByRole('heading', { name: heading }).waitFor({ state: 'visible', timeout: 30_000 });
}

async function enableSmartQueue(page) {
  // Best-effort: try to enable Smart Queue but never block recording if it fails
  try {
    const toggle = page.getByRole('checkbox', { name: 'Smart Queue' });
    const visible = await toggle.isVisible().catch(() => false);
    if (!visible) {
      console.log('  Smart Queue toggle not found — continuing without it');
      return;
    }
    if (await toggle.isChecked()) {
      console.log('  Smart Queue already enabled');
      return;
    }
    await toggle.evaluate((el) => el.click());
    await page.waitForTimeout(1000);
    console.log('  Smart Queue toggled on');
  } catch (error) {
    console.log(`  Smart Queue toggle skipped: ${error.message}`);
  }
}

async function waitForQueue(page) {
  await page.getByRole('heading', { name: /Scored Queue/ }).waitFor({ state: 'visible', timeout: 30_000 });
  await enableSmartQueue(page);
  const firstRow = page.locator(SELECTORS.queueRows).first();
  await firstRow.waitFor({ state: 'visible', timeout: 30_000 }).catch(() => {
    throw new Error('No pending queue row is available. Seed at least two unverified rows before capture.');
  });
  await page.getByRole('columnheader', { name: 'Learning value' }).waitFor({ state: 'visible' });
  return firstRow;
}

async function openFirstQueueItem(page) {
  const firstRow = await waitForQueue(page);
  await firstRow.scrollIntoViewIfNeeded();
  const reviewLink = firstRow.getByRole('link', { name: 'Review →' });
  await reviewLink.click();
  await page.getByRole('heading', { name: 'Review label' }).waitFor({ state: 'visible', timeout: 30_000 });
  await page.getByRole('heading', { name: 'Factor signals' }).waitFor({ state: 'visible', timeout: 30_000 });
  const factorCount = await page.locator(SELECTORS.factorBars).count();
  if (!factorCount) throw new Error('Review detail loaded without any factor bars');
  console.log(`Factor bars rendered from the project schema: ${factorCount}`);
}

async function waitForDashboard(page) {
  await page.getByRole('heading', { name: 'Dashboard' }).waitFor({ state: 'visible', timeout: 30_000 });
  await page.getByRole('heading', { name: 'Compounding accuracy' }).waitFor({ state: 'visible', timeout: 30_000 });
  await page.locator('.recharts-responsive-container').first().waitFor({ state: 'visible', timeout: 30_000 });
}

async function captureScene2(page) {
  console.log('\n=== SCENE 2 — THE CATCH + CORRECTION ===');
  await gotoRoute(page, `/projects/${encodeURIComponent(PROJECT_ID)}/queue`, /Scored Queue/);
  await waitForQueue(page);
  await PAUSE(2_000);
  await page.screenshot({ path: output('dlj_capture_scene2_queue_loaded.png') });

  await openFirstQueueItem(page);
  const factorPanel = page.locator('.card.card-pad').filter({ has: page.getByRole('heading', { name: 'Factor signals' }) });
  await factorPanel.scrollIntoViewIfNeeded();
  await PAUSE(3_000);
  await page.screenshot({ path: output('dlj_capture_scene2_factor_detail.png') });

  const outcome = page.getByRole('combobox', { name: 'Known outcome' });
  const overrideAction = page.getByRole('combobox', { name: 'Override action' });
  await outcome.selectOption('incorrect');
  await overrideAction.selectOption({ index: 1 });
  const verifyResponse = page.waitForResponse(
    (response) => response.request().method() === 'POST' && response.url().includes(`/v1/projects/${PROJECT_ID}/labels/verify`),
    { timeout: 30_000 },
  );
  await page.getByRole('button', { name: 'Override (O)' }).click();
  const response = await verifyResponse;
  if (!response.ok()) throw new Error(`Override failed: HTTP ${response.status()} ${await response.text()}`);
  await PAUSE(2_000);
  await page.screenshot({ path: output('dlj_capture_scene2_override_confirmation.png') });

  await page.getByRole('link', { name: 'Dashboard', exact: true }).click();
  await waitForDashboard(page);
  const chartPanel = page.locator('.card.card-pad').filter({ has: page.getByRole('heading', { name: 'Compounding accuracy' }) });
  await chartPanel.scrollIntoViewIfNeeded();
  await PAUSE(3_000);
  await page.screenshot({ path: output('dlj_capture_scene2_dashboard_trajectory.png') });
}

async function captureScene3(page) {
  console.log('\n=== SCENE 3 — LEARNING PROOF ===');
  await gotoRoute(page, `/projects/${encodeURIComponent(PROJECT_ID)}/dashboard`, 'Dashboard');
  await waitForDashboard(page);
  const chartPanel = page.locator('.card.card-pad').filter({ has: page.getByRole('heading', { name: 'Compounding accuracy' }) });
  await chartPanel.scrollIntoViewIfNeeded();
  await PAUSE(3_000);
  await page.screenshot({ path: output('dlj_capture_scene3_dashboard_trajectory.png') });

  await page.getByRole('link', { name: 'Scored Queue', exact: true }).click();
  await waitForQueue(page);
  await page.screenshot({ path: output('dlj_capture_scene3_queue_reloaded.png') });
  await page.mouse.move(1_300, 720);
  await page.mouse.wheel(0, 420);
  await PAUSE(1_000);
  await page.mouse.wheel(0, 420);
  await PAUSE(2_000);

  await openFirstQueueItem(page);
  await PAUSE(3_000);
  await page.screenshot({ path: output('dlj_capture_scene3_related_item_detail.png') });
}

async function captureScene4(page) {
  console.log('\n=== SCENE 4 — GOVERNANCE ===');
  await gotoRoute(page, `/projects/${encodeURIComponent(PROJECT_ID)}/dashboard`, 'Dashboard');
  await waitForDashboard(page);
  let autonomyPanel = page.locator('.card.card-pad').filter({ has: page.getByRole('heading', { name: 'Autonomy ladder' }) });
  await autonomyPanel.waitFor({ state: 'visible', timeout: 30_000 });
  await autonomyPanel.scrollIntoViewIfNeeded();
  const greenCount = await autonomyPanel.locator(SELECTORS.greenTiers).count();
  console.log(`GREEN badges visible: ${greenCount}`);
  if (greenCount < 3) console.log('WARNING: fewer than three GREEN categories are currently visible.');
  await PAUSE(3_000);
  await autonomyPanel.screenshot({ path: output('dlj_capture_scene4_green_status.png') });

  console.log('To capture GREEN→RED: submit incorrect verifications via API, then reload');
  console.log('Run in a second terminal: node e2e/dlj_trigger_drift.js');
  await PAUSE(5_000);

  await page.reload({ waitUntil: 'domcontentloaded', timeout: 30_000 });
  await waitForDashboard(page);
  autonomyPanel = page.locator('.card.card-pad').filter({ has: page.getByRole('heading', { name: 'Autonomy ladder' }) });
  await autonomyPanel.scrollIntoViewIfNeeded();
  await PAUSE(3_000);
  console.log(`Final badges — GREEN: ${await autonomyPanel.locator(SELECTORS.greenTiers).count()}, AMBER: ${await autonomyPanel.locator(SELECTORS.amberTiers).count()}, RED: ${await autonomyPanel.locator(SELECTORS.redTiers).count()}`);
  await autonomyPanel.screenshot({ path: output('dlj_capture_scene4_final_status.png') });
  const qualitySla = page.locator(SELECTORS.qualitySla);
  if (await qualitySla.isVisible()) {
    await qualitySla.scrollIntoViewIfNeeded();
    await PAUSE(2_000);
    await qualitySla.screenshot({ path: output('dlj_capture_scene4_trust_status.png') });
  }
}

async function main() {
  if (!API_KEY || !PROJECT_ID) {
    console.error('DLJ_API_KEY and DLJ_PROJECT are required.');
    process.exitCode = 1;
    return;
  }

  const project = await getProjectIdentity();
  await preflight(project);
  await waitForEnter('Press Enter to start Scene 2.');

  const browser = await chromium.launch({
    headless: false,
    slowMo: SLOW_MO,
    args: ['--window-size=1920,1080', '--disable-infobars', '--hide-scrollbars=false'],
  });

  try {
    await recordScene(browser, project, 2, captureScene2);
    await waitForEnter('[Scene 2 done. Press Enter for Scene 3]');
    await recordScene(browser, project, 3, captureScene3);
    await waitForEnter('[Scene 3 done. Press Enter for Scene 4]');
    await recordScene(browser, project, 4, captureScene4);
  } finally {
    await browser.close();
  }

  console.log('\n[Scene 4 done. Capture complete.]');
  console.log('Videos: dlj_capture_scene2.webm, dlj_capture_scene3.webm, dlj_capture_scene4.webm');
  console.log('Screenshots: dlj_capture_scene2_*.png, dlj_capture_scene3_*.png, dlj_capture_scene4_*.png');
}

main().catch((error) => {
  console.error(`Capture failed: ${error.stack || error.message}`);
  process.exitCode = 1;
});
