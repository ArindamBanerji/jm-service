/**
 * Add ten unverified labels to the live DLJ video project.
 *
 * The ten API rows are distributed as five Billing, three Returns, and two
 * Technical. Three Billing rows share the hero text and represent unanimous
 * agreement by three annotators on one deliberately wrong category.
 *
 * Usage (PowerShell):
 *   $env:DLJ_API_KEY = "..."
 *   $env:DLJ_PROJECT = "72b47c45-6468-4918-813a-5d7edb9f32c3"
 *   node e2e/dlj_seed_unverified.js
 */

'use strict';

const crypto = require('node:crypto');

const BASE_URL = 'https://dlj.dakshineshwari.net';
const API_KEY = process.env.DLJ_API_KEY;
const PROJECT_ID = process.env.DLJ_PROJECT;

async function api(method, apiPath, body) {
  try {
    const response = await fetch(`${BASE_URL}${apiPath}`, {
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
    let data;
    try {
      data = raw ? JSON.parse(raw) : null;
    } catch {
      data = raw;
    }
    if (!response.ok) {
      console.error(`✗ ${method} ${apiPath}: HTTP ${response.status}`);
      console.error(typeof data === 'string' ? data : JSON.stringify(data, null, 2));
      return { ok: false, status: response.status, data, headers: response.headers };
    }
    console.log(`✓ ${method} ${apiPath}: HTTP ${response.status}`);
    return { ok: true, status: response.status, data, headers: response.headers };
  } catch (error) {
    console.error(`✗ ${method} ${apiPath}: no HTTP response (${error.message})`);
    return { ok: false, status: null, data: null, headers: null };
  }
}

function buildItems(runId) {
  const heroText = 'Customer asks to return an auto-renewed subscription because the purchased service was unusable';
  return [
    // Hero catch: three annotators unanimously choose Billing; expected category is Returns.
    ...['annotator_1', 'annotator_2', 'annotator_3'].map((annotator, index) => ({
      label_id: `${runId}-hero-a${index + 1}`,
      category: 'Billing',
      annotator_id: annotator,
      factors: { model_confidence: 0.08, item_difficulty: 0.98 },
      text: heroText,
      notes: 'HERO CATCH: unanimous planted error; labeled Billing, expected Returns',
    })),
    {
      label_id: `${runId}-billing-04`,
      category: 'Billing',
      annotator_id: 'annotator_1',
      factors: { model_confidence: 0.91, item_difficulty: 0.16 },
      text: 'Customer was charged twice after refreshing the checkout page',
      notes: 'Unverified Scene 3 follow-up item',
    },
    {
      label_id: `${runId}-billing-05`,
      category: 'Billing',
      annotator_id: 'annotator_2',
      factors: { model_confidence: 0.88, item_difficulty: 0.22 },
      text: 'Invoice includes a service fee that was not disclosed before payment',
      notes: 'Unverified video-demo item',
    },
    {
      label_id: `${runId}-returns-01`,
      category: 'Returns',
      annotator_id: 'annotator_1',
      factors: { model_confidence: 0.94, item_difficulty: 0.13 },
      text: 'Damaged package needs a prepaid return label and replacement',
      notes: 'Unverified video-demo item',
    },
    {
      label_id: `${runId}-returns-02`,
      category: 'Returns',
      annotator_id: 'annotator_2',
      factors: { model_confidence: 0.89, item_difficulty: 0.24 },
      text: 'Warehouse received the return but has not checked it in',
      notes: 'Unverified video-demo item',
    },
    {
      label_id: `${runId}-returns-03`,
      category: 'Returns',
      annotator_id: 'annotator_3',
      factors: { model_confidence: 0.86, item_difficulty: 0.29 },
      text: 'Customer wants to exchange an unopened gift for a different size',
      notes: 'Unverified video-demo item',
    },
    {
      label_id: `${runId}-technical-01`,
      category: 'Technical',
      annotator_id: 'annotator_1',
      factors: { model_confidence: 0.93, item_difficulty: 0.15 },
      text: 'Mobile application crashes immediately after authentication',
      notes: 'Unverified video-demo item',
    },
    {
      label_id: `${runId}-technical-02`,
      category: 'Technical',
      annotator_id: 'annotator_2',
      factors: { model_confidence: 0.84, item_difficulty: 0.34 },
      text: 'Password reset link always opens an expired-token error',
      notes: 'Unverified video-demo item',
    },
  ];
}

async function main() {
  if (!API_KEY || !PROJECT_ID) {
    console.error('DLJ_API_KEY and DLJ_PROJECT are required.');
    process.exitCode = 1;
    return;
  }

  const encoded = encodeURIComponent(PROJECT_ID);
  const runId = `video-pending-${Date.now().toString(36)}`;
  const items = buildItems(runId);
  if (items.length !== 10) throw new Error(`Expected 10 rows, built ${items.length}`);

  const counts = items.reduce((result, item) => {
    result[item.category] = (result[item.category] || 0) + 1;
    return result;
  }, {});
  if (counts.Billing !== 5 || counts.Returns !== 3 || counts.Technical !== 2) {
    throw new Error('Fixture category distribution must be 5 Billing, 3 Returns, 2 Technical');
  }

  console.log(`Uploading ${items.length} unverified rows to project ${PROJECT_ID}...`);
  const upload = await api('POST', `/v1/projects/${encoded}/labels/batch`, {
    request_key: `video-pending-${crypto.randomUUID()}`,
    items,
  });
  if (!upload.ok) {
    process.exitCode = 1;
    return;
  }
  console.log(`Scored and left pending: ${upload.data?.batch_size ?? upload.data?.results?.length ?? 0}`);
  console.log('No verification endpoint was called.');

  const pending = await api('GET', `/v1/projects/${encoded}/labels/pending?limit=200&offset=0`);
  if (!pending.ok) {
    process.exitCode = 1;
    return;
  }
  const headerCount = pending.headers?.get('X-Total-Count');
  const responseCount = Array.isArray(pending.data) ? pending.data.length : 0;
  console.log(`Pending queue count: ${headerCount ?? responseCount}`);
  console.log(`Rows returned in this page: ${responseCount}`);
  console.log(`Hero label IDs: ${items.slice(0, 3).map((item) => item.label_id).join(', ')}`);
}

main().catch((error) => {
  console.error(`Unverified seeder failed: ${error.stack || error.message}`);
  process.exitCode = 1;
});
