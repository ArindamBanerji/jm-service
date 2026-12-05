/**
 * DLJ Video — Add more labels to reach GREEN status
 *
 * Uploads additional items to the existing project and verifies them
 * all as correct (verified_outcome=true) to build accuracy and hit
 * the 30-verified threshold per category for AMBER → GREEN.
 *
 * Usage:
 *   $env:DLJ_PROJECT="72b47c45-6468-4918-813a-5d7edb9f32c3"
 *   node dlj_seed_more.js
 */

const crypto = require('crypto');

const BASE_URL = 'https://dlj.dakshineshwari.net';
const API_KEY = process.env.DLJ_API_KEY;
const PROJECT_ID = process.env.DLJ_PROJECT || '72b47c45-6468-4918-813a-5d7edb9f32c3';

if (!API_KEY) { console.error('DLJ_API_KEY not set.'); process.exit(1); }

const headers = { 'X-Api-Key': API_KEY, 'Content-Type': 'application/json' };

async function api(method, endpoint, body) {
  const opts = { method, headers: { ...headers } };
  if (body) opts.body = JSON.stringify(body);
  const res = await fetch(`${BASE_URL}${endpoint}`, opts);
  const text = await res.text();
  if (!res.ok) {
    console.error(`  ${method} ${endpoint} → ${res.status}: ${text.substring(0, 200)}`);
    return null;
  }
  try { return JSON.parse(text); } catch { return text; }
}

const PAUSE = (ms) => new Promise(r => setTimeout(r, ms));
const uuid = () => `seed-more-${crypto.randomUUID()}`;

// 20 more items per category — all correctly labeled
const MORE_BILLING = [
  "Charged sales tax on tax-exempt order",
  "Gift card balance not applied at checkout",
  "Foreign currency conversion fee not disclosed",
  "Installment payment plan showing wrong due date",
  "Corporate purchase order rejected by billing system",
  "Credit memo issued but balance not updated",
  "Duplicate invoice generated for single order",
  "Partial refund amount is incorrect",
  "Annual billing renewed at higher rate without notice",
  "Coupon discount applied to wrong line item",
  "Payment receipt not matching actual charge amount",
  "Billing address update not reflected on next invoice",
  "Autopay failed but no notification was sent",
  "Shipping charges billed separately without warning",
  "Volume discount not applied to qualifying order",
  "Invoice PDF download link is broken",
  "Tax exemption certificate not being honored",
  "Split payment between two cards failed",
  "Billing cycle changed without customer request",
  "Loyalty points not credited after purchase",
];

const MORE_RETURNS = [
  "Return window expired but item was defective on arrival",
  "Exchange request for different color not processing",
  "Restocking fee applied to defective item return",
  "Return pickup never scheduled after request submitted",
  "Partial order return not calculating refund correctly",
  "Gift return should credit to recipient not sender",
  "Bundle item return policy unclear for individual pieces",
  "Return denied because original packaging was recycled",
  "Warranty replacement taking longer than quoted timeframe",
  "Store credit issued instead of original payment refund",
  "Cross-border return shipping cost not covered",
  "Return approved but replacement out of stock",
  "Clearance item return denied despite defect",
  "Electronic item return needs data wipe confirmation",
  "Perishable item arrived spoiled wants full refund",
  "Return tracking shows delivered but refund not issued",
  "Subscription box return policy not clearly stated",
  "Pre-order cancelled but charge already processed",
  "Damaged packaging but item inside is fine",
  "Return request form not loading on mobile",
];

const MORE_TECHNICAL = [
  "Account locked after too many failed login attempts",
  "Profile picture upload timing out on slow connection",
  "Wishlist items disappearing after app update",
  "Order history page loading blank on Safari",
  "Push notifications not arriving on iOS devices",
  "Shopping cart total not updating when removing items",
  "Checkout page freezing when applying promo code",
  "Account merge request between two email addresses",
  "Browser extension conflicting with checkout process",
  "Mobile app dark mode not rendering product images",
  "Saved addresses not appearing in checkout dropdown",
  "Email preferences page returning server error",
  "Product comparison tool not working on tablet",
  "Chat support widget overlapping checkout button",
  "Order tracking map not loading GPS coordinates",
  "Accessibility screen reader skipping price information",
  "Video product reviews not playing in Firefox",
  "Account deletion request not completing after 30 days",
  "Password requirements not displayed during reset flow",
  "Session expires during long checkout on mobile",
];

// Match exactly: label_id, category, annotator_id, factors, text, notes
// (from Codex's working dlj_seed_project.js uploadShape)
const RUN_TOKEN = `more-${Date.now().toString(36)}`;
let itemCounter = 0;

function buildItems() {
  const items = [];
  const addCategory = (texts, category) => {
    texts.forEach((text, i) => {
      ['annotator_1', 'annotator_2', 'annotator_3'].forEach((ann, ai) => {
        itemCounter++;
        items.push({
          label_id: `${RUN_TOKEN}-${String(itemCounter).padStart(3, '0')}`,
          category: category,
          annotator_id: ann,
          text,
          notes: 'DLJ video-demo additional seed item',
          factors: {
            model_confidence: 0.85 + Math.random() * 0.12,
            item_difficulty: 0.08 + Math.random() * 0.20,
          },
        });
      });
    });
  };
  addCategory(MORE_BILLING, 'Billing');
  addCategory(MORE_RETURNS, 'Returns');
  addCategory(MORE_TECHNICAL, 'Technical');
  return items;
}

async function main() {
  console.log('DLJ Video — Seed Additional Data');
  console.log(`Project: ${PROJECT_ID}`);
  console.log('Adding 60 more items (20 per category × 3 annotators = 180 labels)');
  console.log('All correctly labeled — building accuracy toward GREEN.\n');

  // Check current state
  const status = await api('GET', `/v1/projects/${PROJECT_ID}/autonomy`);
  if (status) {
    console.log('Current state:');
    for (const cat of status.categories || []) {
      console.log(`  ${cat.category}: ${cat.tier} (${cat.verified_count} verified, accuracy ${cat.accuracy})`);
    }
    console.log('');
  }

  // Upload in batches of 100
  const items = buildItems();
  console.log(`Uploading ${items.length} label rows...`);

  for (let i = 0; i < items.length; i += 100) {
    const chunk = items.slice(i, i + 100);
    const result = await api('POST', `/v1/projects/${PROJECT_ID}/labels/batch`, {
      request_key: uuid(),
      items: chunk,
    });
    if (result) {
      console.log(`  ✓ Batch ${Math.floor(i/100)+1}: ${chunk.length} labels uploaded + scored`);

      // Verify each item as correct
      const scored = result.results || result.items || [];
      let verified = 0;
      for (const item of scored) {
        const id = item.label_id || item.id;
        const action = item.recommended_action || item.action || 'approve';
        if (!id) continue;

        const vResult = await api('POST', `/v1/projects/${PROJECT_ID}/labels/verify`, {
          label_id: id,
          actual_action: action,
          verified_outcome: true,
          annotator_id: item.annotator_id || 'annotator_1',
          reason: 'Confirmed for DLJ video demo seed',
          notes: 'Additional seed item verified correct',
        });
        if (vResult) verified++;
      }
      console.log(`  ✓ Verified ${verified}/${scored.length} items in batch`);
    } else {
      console.error(`  ✗ Batch at offset ${i} failed`);
    }
    await PAUSE(500);
  }

  // Check updated state
  console.log('\nFinal state:');
  const finalStatus = await api('GET', `/v1/projects/${PROJECT_ID}/autonomy`);
  if (finalStatus) {
    for (const cat of finalStatus.categories || []) {
      console.log(`  ${cat.category}: ${cat.tier} (${cat.verified_count} verified, accuracy ${cat.accuracy})`);
      console.log(`    Next: ${cat.next_tier} — ${cat.next_tier_requirements}`);
    }
    console.log(`  Overall: ${finalStatus.overall_tier}`);
  }

  const dashboard = await api('GET', `/v1/projects/${PROJECT_ID}/dashboard/overview`);
  if (dashboard) {
    console.log(`\n  Overall accuracy: ${(dashboard.overall_accuracy * 100).toFixed(1)}%`);
    console.log(`  Total verified: ${dashboard.total_verified}`);
    console.log(`  Compounding points: ${(dashboard.compounding_curve || []).length}`);
  }

  const sla = await api('GET', `/v1/projects/${PROJECT_ID}/sla`);
  if (sla) {
    console.log(`  SLA: ${sla.gate_status} (${sla.current_accuracy}% vs floor ${sla.floor_pct}%)`);
    console.log(`  Auto-approve: ${sla.auto_approve_active}`);
  }

  console.log(`\nDone. Project: ${PROJECT_ID}`);
  console.log('If GREEN achieved, run: node dlj_video_capture.js');
}

main().catch(err => { console.error('Failed:', err.message); process.exit(1); });
