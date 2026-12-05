/**
 * DLJ Advertisement — Screen Capture Script
 *
 * Captures 3 video segments for Scenes 2, 3, and 4 of the 90-second ad.
 * Run against live DLJ at dlj.dakshineshwari.net with a pre-seeded project.
 *
 * Prerequisites:
 *   1. Node.js 18+ installed
 *   2. npm install playwright
 *   3. npx playwright install chromium
 *   4. A DLJ account with a project containing:
 *      - At least 30 verified labels across 3 categories
 *      - At least one category at GREEN (auto-approval earned)
 *      - Items in the scored queue ranked by learning value
 *      - A second batch ready to load after a correction
 *
 * Usage:
 *   set DLJ_EMAIL=your@email.com
 *   set DLJ_PASSWORD=yourpassword
 *   set DLJ_PROJECT=your-project-id
 *   node dlj_video_capture.js
 *
 * Output:
 *   dlj_scene2_catch.webm      — The flagged item, factor detail, override (19s)
 *   dlj_scene3_learning.webm   — Dashboard update, next batch, related item surfaced (17s)
 *   dlj_scene4_governance.webm — GREEN category, drift, RED revocation (15s)
 */

const { chromium } = require('playwright');
const path = require('path');

const BASE_URL = 'https://dlj.dakshineshwari.net';
const EMAIL = process.env.DLJ_EMAIL;
const PASSWORD = process.env.DLJ_PASSWORD;
const PROJECT_ID = process.env.DLJ_PROJECT;

if (!EMAIL || !PASSWORD || !PROJECT_ID) {
  console.error('Set DLJ_EMAIL, DLJ_PASSWORD, and DLJ_PROJECT environment variables.');
  process.exit(1);
}

// Slow everything down so the recording looks deliberate, not frantic
const SLOW_MO = 150;
const PAUSE = (ms) => new Promise(r => setTimeout(r, ms));

async function login(page) {
  await page.goto(`${BASE_URL}/login`);
  await page.waitForLoadState('networkidle');
  await PAUSE(500);

  await page.fill('input[type="email"], input[name="email"]', EMAIL);
  await PAUSE(300);
  await page.fill('input[type="password"], input[name="password"]', PASSWORD);
  await PAUSE(300);
  await page.click('button[type="submit"]');
  await page.waitForLoadState('networkidle');
  await PAUSE(1000);
  console.log('Logged in');
}

async function navigateToProject(page) {
  // Navigate to the project
  await page.goto(`${BASE_URL}/projects/${PROJECT_ID}`);
  await page.waitForLoadState('networkidle');
  await PAUSE(1000);
  console.log('Project loaded');
}

// ============================================================
// SCENE 2 — THE CATCH + CORRECTION (19 seconds of footage)
//
// What the viewer sees:
//   Item with 3 agreeing labels → DLJ flags it → factor detail →
//   reviewer overrides → confirmation → trajectory ticks up
// ============================================================
async function captureScene2(context, page) {
  console.log('\n=== SCENE 2: The Catch ===');

  // Start recording
  await context.tracing.start({ screenshots: true, snapshots: true });

  // 1. Show the scored queue — items ranked by learning value
  //    Adjust selector to match your queue page
  await page.goto(`${BASE_URL}/projects/${PROJECT_ID}/queue`);
  await page.waitForLoadState('networkidle');
  await PAUSE(2000);
  console.log('  Queue visible');

  // 2. Click the top-ranked flagged item to open its detail
  //    The first item with highest learning value should be the one
  //    with 3 agreeing labels that DLJ flagged
  const firstItem = page.locator('tr, [class*="queue-item"], [class*="label-row"]').first();
  await firstItem.scrollIntoViewIfNeeded();
  await PAUSE(500);
  await firstItem.click();
  await page.waitForLoadState('networkidle');
  await PAUSE(2000);
  console.log('  Item detail open — factor signals visible');

  // 3. Let the viewer read the factor breakdown
  //    The factor signals panel should be visible (Clarity, Subjectivity, etc.)
  await PAUSE(3000);

  // 4. Click Override to correct the label
  //    Look for the Override button
  const overrideBtn = page.locator('button:has-text("Override"), button:has-text("override")');
  if (await overrideBtn.isVisible()) {
    await overrideBtn.click();
    await PAUSE(500);

    // 5. Select the correct category/outcome if a dropdown appears
    const outcomeSelect = page.locator('select[class*="outcome"], select:has-text("Select outcome")');
    if (await outcomeSelect.isVisible()) {
      // Select "correct" or the right outcome
      await outcomeSelect.selectOption({ index: 1 });
      await PAUSE(500);
    }

    // 6. Confirm the override
    const confirmBtn = page.locator('button:has-text("Confirm"), button:has-text("Submit")');
    if (await confirmBtn.isVisible()) {
      await confirmBtn.click();
      await PAUSE(2000);
    }
    console.log('  Override confirmed');
  } else {
    console.log('  WARNING: Override button not found — adjust selector');
  }

  // 7. Navigate to dashboard to show trajectory tick
  await page.goto(`${BASE_URL}/projects/${PROJECT_ID}/dashboard`);
  await page.waitForLoadState('networkidle');
  await PAUSE(3000);
  console.log('  Dashboard — trajectory visible');

  await context.tracing.stop({ path: 'dlj_scene2_trace.zip' });
  console.log('  Scene 2 trace saved');
}

// ============================================================
// SCENE 3 — THE LEARNING PROOF (17 seconds of footage)
//
// What the viewer sees:
//   Dashboard shows correction recorded → queue reloads with
//   next batch → a related item now ranks high
// ============================================================
async function captureScene3(context, page) {
  console.log('\n=== SCENE 3: Learning Proof ===');

  await context.tracing.start({ screenshots: true, snapshots: true });

  // 1. Dashboard — show the updated accuracy trajectory
  //    Should already be on dashboard from Scene 2
  await page.goto(`${BASE_URL}/projects/${PROJECT_ID}/dashboard`);
  await page.waitForLoadState('networkidle');
  await PAUSE(3000);
  console.log('  Dashboard with updated trajectory');

  // 2. Navigate to the queue — this represents "Next batch"
  //    The queue should now show different priorities because of the correction
  await PAUSE(1000);
  await page.goto(`${BASE_URL}/projects/${PROJECT_ID}/queue`);
  await page.waitForLoadState('networkidle');
  await PAUSE(3000);
  console.log('  Queue reloaded — next batch');

  // 3. Scroll slowly to show the re-ranked items
  //    A related item should now be ranked higher
  await page.mouse.move(960, 400);
  await PAUSE(500);
  await page.mouse.wheel(0, 200);
  await PAUSE(1500);
  await page.mouse.wheel(0, 200);
  await PAUSE(2000);

  // 4. Click the newly surfaced related item to show its detail
  const relatedItem = page.locator('tr, [class*="queue-item"], [class*="label-row"]').nth(0);
  await relatedItem.click();
  await page.waitForLoadState('networkidle');
  await PAUSE(3000);
  console.log('  Related item detail — surfaced because of earlier correction');

  await context.tracing.stop({ path: 'dlj_scene3_trace.zip' });
  console.log('  Scene 3 trace saved');
}

// ============================================================
// SCENE 4 — GOVERNANCE (15 seconds of footage)
//
// What the viewer sees:
//   Category at GREEN (auto-approval earned) → drift event →
//   status flips to RED → items route back to review queue
// ============================================================
async function captureScene4(context, page) {
  console.log('\n=== SCENE 4: Governance ===');

  await context.tracing.start({ screenshots: true, snapshots: true });

  // 1. Navigate to dashboard — show the autonomy ladder
  await page.goto(`${BASE_URL}/projects/${PROJECT_ID}/dashboard`);
  await page.waitForLoadState('networkidle');
  await PAUSE(2000);

  // 2. Scroll to the autonomy ladder section
  const autonomySection = page.locator('text=Autonomy ladder, text=autonomy, [class*="autonomy"]');
  if (await autonomySection.isVisible()) {
    await autonomySection.scrollIntoViewIfNeeded();
  }
  await PAUSE(3000);
  console.log('  Autonomy ladder visible — look for GREEN category');

  // -------------------------------------------------------
  // NOTE: The GREEN → RED drift transition requires either:
  //
  // Option A: Pre-seed the project so one category is GREEN,
  //   then submit several incorrect verifications to trigger
  //   drift. Run this DURING the recording.
  //
  // Option B: Record two separate states (GREEN, then RED
  //   after submitting bad data) and cross-dissolve in editing.
  //
  // Option C: If the product has an admin/staging endpoint
  //   that can simulate drift, use it here.
  //
  // The script below uses Option A — it submits overrides
  // that should trigger conservation breach. Adjust the
  // number and target category based on your data.
  // -------------------------------------------------------

  // 3. If using Option A: submit incorrect verifications to trigger drift
  //    Go to queue, find items in the GREEN category, override incorrectly
  console.log('  To capture GREEN→RED: submit incorrect verifications now');
  console.log('  Then return to dashboard to show the transition');

  // Manual step: override several items in the GREEN category incorrectly
  // This triggers the conservation gate to revoke automation
  await PAUSE(5000);  // Time to perform manual overrides if needed

  // 4. Reload dashboard to show the transition
  await page.reload();
  await page.waitForLoadState('networkidle');
  await PAUSE(3000);

  if (await autonomySection.isVisible()) {
    await autonomySection.scrollIntoViewIfNeeded();
  }
  await PAUSE(3000);
  console.log('  Dashboard after drift — category should be RED');

  await context.tracing.stop({ path: 'dlj_scene4_trace.zip' });
  console.log('  Scene 4 trace saved');
}

// ============================================================
// MAIN — Run all three scene captures
// ============================================================
async function main() {
  console.log('DLJ Advertisement — Screen Capture');
  console.log(`Target: ${BASE_URL}`);
  console.log(`Project: ${PROJECT_ID}`);
  console.log('');

  const browser = await chromium.launch({
    headless: false,       // Show the browser — you'll screen-record it
    slowMo: SLOW_MO,       // Deliberate pace for video
    args: [
      '--window-size=1920,1080',
      '--disable-infobars',
    ],
  });

  const context = await browser.newContext({
    viewport: { width: 1920, height: 1080 },
    recordVideo: {
      dir: './',
      size: { width: 1920, height: 1080 },
    },
  });

  const page = await context.newPage();

  try {
    await login(page);
    await navigateToProject(page);

    // Capture each scene
    // Run them in sequence — each builds on the previous state

    console.log('\n--- PRE-FLIGHT ---');
    console.log('Before starting, verify:');
    console.log('  1. The scored queue has flagged items with 3 agreeing labels');
    console.log('  2. The dashboard shows the autonomy ladder');
    console.log('  3. At least one category is GREEN');
    console.log('  4. A second batch of items is ready to appear after correction');
    console.log('');
    console.log('Press Enter to start recording...');

    // Wait for manual confirmation
    await new Promise(resolve => {
      process.stdin.once('data', resolve);
    });

    await captureScene2(context, page);

    console.log('\nScene 2 done. Press Enter to continue to Scene 3...');
    await new Promise(resolve => {
      process.stdin.once('data', resolve);
    });

    await captureScene3(context, page);

    console.log('\nScene 3 done. Press Enter to continue to Scene 4...');
    console.log('NOTE: You may need to manually trigger drift before this scene.');
    await new Promise(resolve => {
      process.stdin.once('data', resolve);
    });

    await captureScene4(context, page);

  } finally {
    await page.close();
    await context.close();
    await browser.close();
  }

  console.log('\n=== CAPTURE COMPLETE ===');
  console.log('Output files:');
  console.log('  Trace files: dlj_scene2_trace.zip, dlj_scene3_trace.zip, dlj_scene4_trace.zip');
  console.log('  Video: check the current directory for .webm files');
  console.log('');
  console.log('Post-processing:');
  console.log('  1. Extract key frames from traces: npx playwright show-trace dlj_scene2_trace.zip');
  console.log('  2. The .webm video from recordVideo captures the full browser session');
  console.log('  3. Use OBS or similar to screen-record the browser directly for higher quality');
  console.log('  4. Trim each scene to the storyboard timings in dlj_ad_storyboard_v4.md');
  console.log('');
  console.log('Recommended: Run this script with OBS recording the browser window');
  console.log('simultaneously — Playwright recordVideo is good for reference,');
  console.log('OBS gives you the final production footage.');
}

main().catch(err => {
  console.error('Capture failed:', err.message);
  process.exit(1);
});
