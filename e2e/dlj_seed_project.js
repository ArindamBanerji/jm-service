/**
 * Seed the production DLJ API for the 90-second Support Tickets video.
 *
 * Run manually (this mutates production):
 *   PowerShell: $env:DLJ_API_KEY = "..."; node e2e/dlj_seed_project.js
 *   Bash:       DLJ_API_KEY="..." node e2e/dlj_seed_project.js
 *
 * API contract verified against backend/static/dlj_client.py, the FastAPI
 * routers/Pydantic models, and the Playwright E2E tests on 2026-12-01:
 *   Auth:   X-Api-Key: <DLJ_API_KEY>
 *   Create: POST /v1/projects
 *   Score:  POST /v1/projects/{project_id}/labels/batch
 *           (batch import scores synchronously; there is no project /score call)
 *   Verify: POST /v1/projects/{project_id}/labels/verify
 *   Queue:  GET  /v1/projects/{project_id}/labels/pending
 *   Smart:  GET  /v1/projects/{project_id}/next-batch
 *   Status: GET  /v1/projects/{project_id}/autonomy and /dashboard/*
 */

'use strict';

const { chromium } = require('@playwright/test');

const BASE_URL = 'https://dlj.dakshineshwari.net';
const API_KEY = process.env.DLJ_API_KEY;
const PROJECT_NAME = 'DLJ Video Demo — Support Tickets';
const CATEGORIES = ['Billing', 'Returns', 'Technical'];
const FACTORS = ['model_confidence', 'item_difficulty'];
const ACTIONS = ['approve', 'reject'];
const ANNOTATORS = ['annotator_1', 'annotator_2', 'annotator_3'];

const DEMO_ITEMS = [
  // Five correctly labeled Billing tickets.
  {
    text: 'Customer was charged twice for the same order and requests a duplicate-charge refund',
    label: 'Billing',
    factors: { model_confidence: 0.96, item_difficulty: 0.12 },
  },
  {
    text: 'Invoice total includes an unexpected service fee that was not shown at checkout',
    label: 'Billing',
    factors: { model_confidence: 0.91, item_difficulty: 0.18 },
  },
  {
    text: 'Credit card payment was declined but the customer bank shows a completed charge',
    label: 'Billing',
    factors: { model_confidence: 0.88, item_difficulty: 0.25 },
  },
  {
    text: 'Customer needs a corrected tax invoice for a business purchase',
    label: 'Billing',
    factors: { model_confidence: 0.94, item_difficulty: 0.14 },
  },
  {
    text: 'Promotional discount was accepted but not applied to the final payment',
    label: 'Billing',
    factors: { model_confidence: 0.90, item_difficulty: 0.20 },
  },

  // Five correctly labeled Returns tickets.
  {
    text: 'Customer received the wrong size and wants to exchange the unopened item',
    label: 'Returns',
    factors: { model_confidence: 0.95, item_difficulty: 0.10 },
  },
  {
    text: 'Package arrived damaged and the customer requests a prepaid return label',
    label: 'Returns',
    factors: { model_confidence: 0.97, item_difficulty: 0.08 },
  },
  {
    text: 'Customer wants to return an unused gift that is still within the return window',
    label: 'Returns',
    factors: { model_confidence: 0.93, item_difficulty: 0.15 },
  },
  {
    text: 'Returned item reached the warehouse but the return has not been checked in',
    label: 'Returns',
    factors: { model_confidence: 0.86, item_difficulty: 0.28 },
  },
  {
    text: 'Customer asks whether an opened accessory is eligible for return',
    label: 'Returns',
    factors: { model_confidence: 0.89, item_difficulty: 0.24 },
  },

  // Four correctly labeled Technical tickets.
  {
    text: 'Mobile app crashes immediately after the latest update',
    label: 'Technical',
    factors: { model_confidence: 0.98, item_difficulty: 0.07 },
  },
  {
    text: 'Password reset link opens an expired-token error every time',
    label: 'Technical',
    factors: { model_confidence: 0.96, item_difficulty: 0.11 },
  },
  {
    text: 'Order tracking page stays blank in both Chrome and Safari',
    label: 'Technical',
    factors: { model_confidence: 0.92, item_difficulty: 0.17 },
  },
  {
    text: 'Two-factor authentication code is never delivered to the registered phone',
    label: 'Technical',
    factors: { model_confidence: 0.90, item_difficulty: 0.22 },
  },

  // Three deliberately wrong labels; every annotator agrees on the same wrong label.
  {
    text: 'Subscription auto-renewed but customer actually wants to dispute the charge amount not the renewal itself',
    label: 'Billing',
    expectedLabel: 'Returns',
    plantedError: true,
    factors: { model_confidence: 0.82, item_difficulty: 0.66 },
  },
  {
    text: 'Refund approved but payment gateway shows pending — customer wants escalation to manager',
    label: 'Billing',
    expectedLabel: 'Technical',
    plantedError: true,
    factors: { model_confidence: 0.78, item_difficulty: 0.72 },
  },
  {
    text: 'Return label not working because shipping address is international — not a Technical issue',
    label: 'Technical',
    expectedLabel: 'Returns',
    plantedError: true,
    factors: { model_confidence: 0.80, item_difficulty: 0.69 },
  },
];

function progress(step, message) {
  console.log(`\n[${step}] ${message}`);
}

function pretty(value) {
  return JSON.stringify(value, null, 2);
}

async function apiCall(method, path, { body, label = `${method} ${path}` } = {}) {
  const url = `${BASE_URL}${path}`;
  try {
    const response = await fetch(url, {
      method,
      redirect: 'manual',
      signal: AbortSignal.timeout(30_000),
      headers: {
        'X-Api-Key': API_KEY,
        Accept: 'application/json',
        ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });

    const raw = await response.text();
    let data = null;
    if (raw) {
      try {
        data = JSON.parse(raw);
      } catch {
        data = raw;
      }
    }

    if (!response.ok) {
      console.error(`  ✗ ${label} failed: HTTP ${response.status}`);
      return { ok: false, status: response.status, data };
    }

    console.log(`  ✓ ${label}: HTTP ${response.status}`);
    return { ok: true, status: response.status, data };
  } catch (error) {
    console.error(`  ✗ ${label} failed before an HTTP response: ${error.message}`);
    return { ok: false, status: null, data: null, error };
  }
}

function makeRows(runToken) {
  return DEMO_ITEMS.flatMap((item, itemIndex) =>
    ANNOTATORS.map((annotator, annotatorIndex) => ({
      label_id: `${runToken}-ticket-${String(itemIndex + 1).padStart(2, '0')}-a${annotatorIndex + 1}`,
      category: item.label,
      annotator_id: annotator,
      factors: item.factors,
      text: item.text,
      notes: item.plantedError
        ? `Planted video-demo error: expected category ${item.expectedLabel}`
        : 'DLJ video-demo control item',
      _conceptIndex: itemIndex,
      _plantedError: Boolean(item.plantedError),
      _expectedLabel: item.expectedLabel || item.label,
    })),
  );
}

function csvRows(csvPath, runToken) {
  const fs = require('node:fs');
  const { createRequire } = require('node:module');
  const path = require('node:path');
  const frontendRequire = createRequire(path.resolve(__dirname, '../frontend/package.json'));
  const csv = frontendRequire('papaparse').parse(fs.readFileSync(csvPath, 'utf8'), {
    header: true, skipEmptyLines: true,
  });
  if (csv.errors.length) throw new Error('Invalid seed CSV');
  return csv.data.map(({ text, label, annotator }, index) => {
    if (!text || !CATEGORIES.includes(label) || !annotator) throw new Error('Invalid seed row');
    const lower = text.toLowerCase();
    const technical = lower.includes('dispute the charge amount') || lower.includes('payment gateway shows pending');
    const shipping = lower.includes('shipping address is international');
    return {
      label_id: `${runToken}-${index + 1}`, category: label, annotator_id: annotator, text,
      // These three-column demo exports have no measured factor values.
      factors: { model_confidence: 0.5, item_difficulty: 0.5 },
      _plantedError: technical || shipping, _expectedLabel: shipping ? 'Returns' : technical ? 'Technical' : label,
    };
  });
}

function uploadShape(row) {
  // Strip script-only metadata. The remaining keys exactly match ProjectImportItem.
  return {
    label_id: row.label_id,
    category: row.category,
    annotator_id: row.annotator_id,
    factors: row.factors,
    text: row.text,
    notes: row.notes,
  };
}

function oppositeAction(action) {
  return action === 'approve' ? 'reject' : 'approve';
}

async function createProject(publicDomainId) {
  progress('1/7', 'Creating the project');
  const result = await apiCall('POST', '/v1/projects', {
    label: 'Create project',
    body: {
      name: PROJECT_NAME,
      public_domain_id: publicDomainId,
      categories: CATEGORIES,
      factors: FACTORS,
      actions: ACTIONS,
      content_type: 'text',
      label_schema: 'single',
    },
  });
  if (result.ok) {
    console.log(`  Project ID: ${result.data.id}`);
    console.log(`  Public domain ID: ${result.data.public_domain_id}`);
    return result.data;
  }

  console.log('  Continuing: project-dependent steps will be skipped because creation failed.');
  return null;
}

async function uploadAndScore(projectId, rows, requestKey) {
  progress('2/7', 'Uploading 17 items × 3 annotators (51 rows)');
  const result = await apiCall('POST', `/v1/projects/${encodeURIComponent(projectId)}/labels/batch`, {
    label: 'Upload and score batch',
    body: {
      request_key: requestKey,
      items: rows.map(uploadShape),
    },
  });

  progress('3/7', 'Reading synchronous scoring results');
  if (!result.ok) {
    console.log('  Scoring did not return results; verification will be skipped safely.');
    return new Map();
  }

  const results = Array.isArray(result.data.results) ? result.data.results : [];
  const byId = new Map(results.map((entry) => [entry.label_id, entry]));
  const conservation = {};
  for (const entry of results) {
    conservation[entry.conservation_status] = (conservation[entry.conservation_status] || 0) + 1;
  }
  console.log(`  Scored rows: ${results.length}/${rows.length}`);
  console.log(`  Conservation statuses: ${pretty(conservation)}`);
  return byId;
}

async function verifyRows(projectId, rows, scoredById) {
  progress('4/7', 'Verifying 42 correct rows and overriding 9 planted-error rows');
  let confirmed = 0;
  let overridden = 0;
  let failed = 0;
  let skipped = 0;

  for (const [index, row] of rows.entries()) {
    const score = scoredById.get(row.label_id);
    if (!score || !ACTIONS.includes(score.recommended_action)) {
      console.error(`  ✗ ${row.label_id}: skipped; no valid scoring recommendation was returned`);
      skipped += 1;
      continue;
    }

    const verifiedOutcome = !row._plantedError;
    const actualAction = verifiedOutcome
      ? score.recommended_action
      : oppositeAction(score.recommended_action);
    const result = await apiCall(
      'POST',
      `/v1/projects/${encodeURIComponent(projectId)}/labels/verify`,
      {
        label: `Verify row ${index + 1}/${rows.length} (${row.label_id})`,
        body: {
          label_id: row.label_id,
          actual_action: actualAction,
          verified_outcome: verifiedOutcome,
          annotator_id: row.annotator_id,
          reason: verifiedOutcome
            ? 'Confirmed for the DLJ support-ticket video demo'
            : `Planted error override: labeled ${row.category}; expected ${row._expectedLabel}`,
          notes: row._plantedError
            ? 'Intentional unanimous annotator error for the demo correction flow'
            : 'Verified control row',
        },
      },
    );

    if (!result.ok) {
      failed += 1;
    } else if (verifiedOutcome) {
      confirmed += 1;
    } else {
      overridden += 1;
    }
  }

  console.log(`  Verification summary: ${confirmed} confirmed, ${overridden} overridden, ${failed} failed, ${skipped} skipped`);
  if (failed || skipped) throw new Error("Incomplete verification");
}

async function printStatus(projectId) {
  progress('5/7', 'Checking queue, conservation, and dashboard status');
  const encoded = encodeURIComponent(projectId);
  const endpoints = [
    ['Pending queue', `/v1/projects/${encoded}/labels/pending?limit=50&offset=0`],
    ['Smart next batch', `/v1/projects/${encoded}/next-batch?n=50&offset=0`],
    ['Conservation/autonomy', `/v1/projects/${encoded}/autonomy`],
    ['Quality SLA', `/v1/projects/${encoded}/sla`],
    ['Dashboard overview', `/v1/projects/${encoded}/dashboard/overview`],
    ['Dashboard corrections', `/v1/projects/${encoded}/dashboard/corrections`],
    ['Dashboard compounding', `/v1/projects/${encoded}/dashboard/compounding?window=10`],
    ['Dashboard agreement', `/v1/projects/${encoded}/dashboard/iaa`],
  ];

  for (const [label, path] of endpoints) {
    await apiCall('GET', path, { label });
  }
}

async function openBrowser(project) {
  progress('6/7', 'Opening the project dashboard in Playwright');
  let browser;
  try {
    browser = await chromium.launch({ headless: false });
    const context = await browser.newContext({
      storageState: { cookies: [], origins: [{ origin: new URL(BASE_URL).origin, localStorage: [
        { name: 'rgi-api-key', value: API_KEY },
        { name: 'rgi-domain', value: project.public_domain_id },
      ] }] },
    });
    const page = await context.newPage();
    const target = project.id
      ? `/#/projects/${encodeURIComponent(project.id)}/dashboard`
      : '/';
    const dashboardUrl = `${BASE_URL}${target}`;
    await page.goto(dashboardUrl, { waitUntil: 'domcontentloaded', timeout: 30_000 });
    console.log(`  ✓ Browser opened at ${dashboardUrl}`);
    console.log("  ✓ localStorage['rgi-api-key'] and localStorage['rgi-domain'] are set");

    progress('7/7', 'Seed flow complete');
    if (process.stdin.isTTY) {
      console.log('  Browser is ready for the video. Press Enter to close it and exit.');
      await new Promise((resolve) => process.stdin.once('data', resolve));
    } else {
      console.log('  Non-interactive shell detected; keeping the browser open for 10 seconds.');
      await new Promise((resolve) => setTimeout(resolve, 10_000));
    }
  } catch (error) {
    console.error(`  ✗ Browser step failed: ${error.message}`);
  } finally {
    if (browser) await browser.close();
  }
}

async function main(csvPath) {
  if (!API_KEY) {
    console.error('DLJ_API_KEY is required. No production calls were made.');
    process.exitCode = 1;
    return;
  }

  if (DEMO_ITEMS.length !== 17) throw new Error(`Expected 17 conceptual items, found ${DEMO_ITEMS.length}`);
  const correctItems = DEMO_ITEMS.filter((item) => !item.plantedError);
  const plantedErrors = DEMO_ITEMS.filter((item) => item.plantedError);
  if (correctItems.length !== 14 || plantedErrors.length !== 3) {
    throw new Error('Fixture must contain 14 correct items and 3 planted errors');
  }

  const runToken = `video-${Date.now().toString(36)}`;
  const publicDomainId = `dlj-video-demo-support-tickets-${Date.now()}`;
  const rows = csvPath ? csvRows(csvPath, runToken) : makeRows(runToken);
  if (rows.length !== 51) throw new Error(`Expected 51 label rows, found ${rows.length}`);

  console.log(`DLJ production seed target: ${BASE_URL}`);
  console.log(`Fixture: ${DEMO_ITEMS.length} conceptual items, ${rows.length} label rows, ${ANNOTATORS.length} annotators`);

  const project = await createProject(publicDomainId);
  if (!project?.id) throw new Error('Project creation failed');
  const scoredById = await uploadAndScore(project.id, rows, `video-seed-${runToken}`);
  if (scoredById.size !== rows.length) throw new Error("Incomplete batch receipt");
  await verifyRows(project.id, rows, scoredById);
  await printStatus(project.id);
  await openBrowser(project);
}

module.exports = { main, csvRows };
if (require.main === module) {
  main().catch((error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
}
