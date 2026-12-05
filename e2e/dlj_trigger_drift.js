/**
 * Add enough consecutive incorrect Billing outcomes to force the category's
 * conservation gate to RED.
 *
 * WARNING: this intentionally mutates production evidence.
 * Run only during the Scene 4 governance capture:
 *   $env:DLJ_API_KEY = "..."
 *   $env:DLJ_PROJECT = "72b47c45-6468-4918-813a-5d7edb9f32c3"
 *   node e2e/dlj_trigger_drift.js
 */

'use strict';

const crypto = require('node:crypto');

const BASE_URL = 'https://dlj.dakshineshwari.net';
const API_KEY = process.env.DLJ_API_KEY;
const PROJECT_ID = process.env.DLJ_PROJECT;
const BILLING = 'Billing';
const CONSERVATION_WINDOW = 400;
const RATE_WINDOW = 20;
const BATCH_LIMIT = 100;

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
      return { ok: false, status: response.status, data };
    }
    console.log(`✓ ${method} ${apiPath}: HTTP ${response.status}`);
    return { ok: true, status: response.status, data };
  } catch (error) {
    console.error(`✗ ${method} ${apiPath}: no HTTP response (${error.message})`);
    return { ok: false, status: null, data: null };
  }
}

function categoryStatus(payload, category) {
  return payload?.categories?.find((entry) => entry.category.toLowerCase() === category.toLowerCase()) || null;
}

function factorsFor(names, index) {
  return Object.fromEntries(names.map((name, factorIndex) => {
    if (name === 'model_confidence') return [name, 0.82 + (index % 10) * 0.015];
    if (name === 'item_difficulty') return [name, 0.18 + (index % 10) * 0.025];
    return [name, Math.min(0.9, 0.35 + ((index + factorIndex) % 6) * 0.1)];
  }));
}

function opposite(action) {
  if (action === 'approve') return 'reject';
  if (action === 'reject') return 'approve';
  return action;
}

async function main() {
  if (!API_KEY || !PROJECT_ID) {
    console.error('DLJ_API_KEY and DLJ_PROJECT are required.');
    process.exitCode = 1;
    return;
  }

  console.log('WARNING: intentionally adding enough incorrect Billing outcomes to force RED in production.');
  const encoded = encodeURIComponent(PROJECT_ID);
  const beforeResult = await api('GET', `/v1/projects/${encoded}/autonomy`);
  const before = categoryStatus(beforeResult.data, BILLING);
  if (!before || !Number.isInteger(before.verified_count) || typeof before.accuracy !== 'number') {
    console.error('Could not read the current Billing tier/count/accuracy; refusing to calculate drift volume.');
    process.exitCode = 1;
    return;
  }
  console.log(`Billing before: ${before ? `${before.tier.toUpperCase()} · ${(before.accuracy * 100).toFixed(1)}% · ${before.verified_count} verified` : 'unavailable'}`);

  if (before.tier === 'red') {
    console.log('Billing is already RED; no production evidence was added.');
    return;
  }

  // Accuracy thresholds alone can only demote AUTONOMOUS→GREEN→AMBER.
  // RED requires a failed conservation gate. Per-category gates establish
  // baseline_accuracy at verification 400 and then compare the last 20
  // outcomes against 85% of that baseline. Consecutive false outcomes reach
  // verification 400 and leave a zero-accuracy short window, deterministically
  // failing L3_rate. If a baseline already exists, 20 false outcomes suffice.
  const incorrectNeeded = Math.max(RATE_WINDOW, CONSERVATION_WINDOW - before.verified_count);
  const correctBefore = Math.round(before.accuracy * before.verified_count);
  const projectedCount = before.verified_count + incorrectNeeded;
  const projectedAccuracy = correctBefore / projectedCount;
  console.log(`Calculated incorrect outcomes required: ${incorrectNeeded}`);
  console.log(`Reason: reach/retain the ${CONSERVATION_WINDOW}-outcome baseline and make the last ${RATE_WINDOW} outcomes all false.`);
  console.log(`Projected cumulative Billing accuracy: ${(projectedAccuracy * 100).toFixed(1)}% (${correctBefore}/${projectedCount}).`);

  const factorResult = await api('GET', `/v1/projects/${encoded}/dashboard/factors`);
  const factorNames = factorResult.ok && Array.isArray(factorResult.data?.factor_names)
    ? factorResult.data.factor_names
    : [];
  if (factorNames.length < 2) {
    console.error('Could not discover the project factor schema; refusing to submit an invalid batch.');
    process.exitCode = 1;
    return;
  }
  console.log(`Project factors: ${factorNames.join(', ')}`);

  const runId = `video-drift-${Date.now().toString(36)}`;
  const items = Array.from({ length: incorrectNeeded }, (_, index) => ({
    label_id: `${runId}-${String(index + 1).padStart(2, '0')}`,
    category: BILLING,
    factors: factorsFor(factorNames, index),
    text: `Governance drift probe ${index + 1}: billing evidence intentionally adjudicated incorrectly`,
    notes: 'Intentional Scene 4 conservation-drift probe',
  }));

  let verified = 0;
  let finalStatus = before;
  for (let offset = 0; offset < items.length; offset += BATCH_LIMIT) {
    const chunk = items.slice(offset, offset + BATCH_LIMIT);
    const upload = await api('POST', `/v1/projects/${encoded}/labels/batch`, {
      request_key: `video-drift-${crypto.randomUUID()}`,
      items: chunk,
    });
    const scores = upload.ok && Array.isArray(upload.data?.results) ? upload.data.results : [];
    console.log(`Batch ${Math.floor(offset / BATCH_LIMIT) + 1}: scored ${scores.length}/${chunk.length}`);
    if (scores.length !== chunk.length) {
      console.error('A batch was not fully scored; stopping to avoid claiming deterministic demotion.');
      process.exitCode = 1;
      break;
    }

    for (const score of scores) {
      const result = await api('POST', `/v1/projects/${encoded}/labels/verify`, {
        label_id: score.label_id,
        actual_action: opposite(score.recommended_action),
        verified_outcome: false,
        reason: 'Intentional incorrect verification for Scene 4 governance demonstration',
        notes: `Drift probe ${verified + 1} of ${incorrectNeeded}`,
      });
      if (result.ok) verified += 1;
      else process.exitCode = 1;
    }

    const checkpointResult = await api('GET', `/v1/projects/${encoded}/autonomy`);
    finalStatus = categoryStatus(checkpointResult.data, BILLING) || finalStatus;
    console.log(`Checkpoint: ${finalStatus.tier.toUpperCase()} · ${(finalStatus.accuracy * 100).toFixed(1)}% · ${finalStatus.verified_count} verified`);
    if (finalStatus.tier === 'red') break;
  }

  console.log(`Incorrect verifications recorded: ${verified}/${incorrectNeeded}`);

  const afterResult = await api('GET', `/v1/projects/${encoded}/autonomy`);
  const after = categoryStatus(afterResult.data, BILLING) || finalStatus;
  console.log(`Billing after: ${after ? `${after.tier.toUpperCase()} · ${(after.accuracy * 100).toFixed(1)}% · ${after.verified_count} verified` : 'unavailable'}`);

  if (after?.tier === 'red') {
    console.log(`SUCCESS: Billing dropped from ${before.tier.toUpperCase()} to RED. Reload Scene 4.`);
  } else {
    console.error(`FAILED TO REACH RED: Billing remains ${after?.tier?.toUpperCase() ?? 'UNKNOWN'}. Do not claim a GREEN→RED transition.`);
    process.exitCode = 1;
  }
}

main().catch((error) => {
  console.error(`Drift helper failed: ${error.stack || error.message}`);
  process.exitCode = 1;
});
