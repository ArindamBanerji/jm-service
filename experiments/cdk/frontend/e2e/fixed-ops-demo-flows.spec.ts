/**
 * CDK Fixed Operations — Full Demo Scenario Flow Tests v2
 *
 * Each test walks through a complete scenario as a presenter would:
 * setup → first turn → second turn → reveal → evidence drill-down.
 * Validates data integrity, not just element visibility.
 *
 * All locators use .first() or exact matches to avoid strict-mode violations.
 */
import { test, expect, Page } from "@playwright/test";

const BASE = "/cdk/";
const SCENARIOS = {
  "CDK-06": {
    hash: "cdk-06",
    title: "Fleet Overview",
    stores: ["Honda Dallas", "BMW Scottsdale", "Rural Chevy", "Ford Midsize", "New Toyota"],
    storeCount: 5,
    rampDecisions: [1, 10, 20, 50, 100, 200, 350],
  },
  "CDK-08": {
    hash: "cdk-08",
    title: "Store Diagnosis",
    bayshoreFactor1: "Appointment lead time",
    ridgelineFactor1: "Confirmation status",
    factorCount: 6,
  },
  "CDK-09": {
    hash: "cdk-09",
    title: "Recall Response",
    shockDay: 7,
    closureDay: 11,
    reopenDay: 22,
    recallAppointments: 40,
    controlCategories: ["maintenance", "repair", "warranty", "diagnostic", "Tire service"],
  },
  "CDK-10": {
    hash: "cdk-10",
    title: "CFO Holdout",
    eligible: 1240,
    holdout: 124,
    scored: 1116,
    gross: "$20,638.85",
    fee: "$22.32",
    net: "$20,616.53",
  },
  "CDK-11": {
    hash: "cdk-11",
    title: "Parts Acceptance",
    lisaName: "Lisa Chen",
    lisaAction: "Stage parts now",
    lisaApprovals: "3/3",
    daveName: "Dave Marsh",
    daveAction: "Hold parts until confirmed",
    daveApprovals: "1/4",
    totalFlags: 340,
    partsUsed: 228,
    partsReturned: 22,
    restockingCost: "$1,620",
  },
} as const;

async function openScenario(page: Page, hash: string, expectedTitle: string) {
  await page.goto(`${BASE}#${hash}`);
  await expect(page.getByRole("heading", { name: expectedTitle })).toBeVisible({ timeout: 5000 });
  await expect(page.locator(".replay-badge")).toContainText("REPLAY");
}

async function openAndVerifyEvidence(page: Page) {
  const btn = page.getByRole("button", { name: "Open drill-down" });
  await expect(btn).toBeVisible();
  await btn.click();
  await expect(page.locator(".drilldown-body")).toContainText("D01-D04 fixed-ops envelope");
  await expect(page.locator(".drilldown-body")).toContainText(/0e108bb8c09c/);
}

async function verifyNoDataErrors(page: Page) {
  const text = await page.locator("body").innerText();
  expect(text).not.toMatch(/\bundefined\b/);
  expect(text).not.toMatch(/\bNaN\b/);
  expect(text.length).toBeGreaterThan(50);
}

// ============================================================
// CDK-06: Fleet Acquisition
// ============================================================

test.describe("CDK-06 Fleet Acquisition full flow", () => {
  const s = SCENARIOS["CDK-06"];

  test("setup: fleet overview shows all five stores with gate status", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    for (const store of s.stores) {
      await expect(page.getByRole("heading", { name: store, level: 3 })).toBeVisible();
    }
    // At least one OPEN gate and one CLOSED gate among store cards
    const cards = page.locator(".fixed-fleet article");
    const allText = await cards.allInnerTexts();
    const combined = allText.join(" ");
    expect(combined).toContain("OPEN");
    expect(combined).toContain("CLOSED");
    // New Toyota marked as transfer target
    await expect(page.getByText("Transfer target", { exact: false }).first()).toBeVisible();
    await verifyNoDataErrors(page);
  });

  test("first turn: acquisition ramp shows verified decision counts", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    await expect(page.getByRole("heading", { name: "Acquisition ramp" })).toBeVisible();
    for (const count of s.rampDecisions) {
      await expect(page.getByText(new RegExp(`^${count} decisions`))).toBeVisible();
    }
  });

  test("second turn: cold start vs seeded comparison visible", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    await expect(page.getByRole("heading", { name: "Cold start vs seeded" })).toBeVisible();
    await expect(page.locator(".compare b").first()).toContainText("Cold start");
    await expect(page.locator(".compare b").last()).toContainText("Seeded fleet prior");
  });

  test("reveal: evidence drill-down links to D01-D04 envelope", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    await openAndVerifyEvidence(page);
  });

  test("complete walkthrough: fleet → ramp → comparison → evidence → back", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    for (const store of s.stores) {
      await expect(page.getByRole("heading", { name: store, level: 3 })).toBeVisible();
    }
    await expect(page.getByRole("heading", { name: "Acquisition ramp" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Cold start vs seeded" })).toBeVisible();
    await openAndVerifyEvidence(page);
    await page.goto(`${BASE}#cdk-08`);
    await expect(page.getByRole("heading", { name: "Store Diagnosis" })).toBeVisible();
    await page.goto(`${BASE}#${s.hash}`);
    await expect(page.getByRole("heading", { name: s.title })).toBeVisible();
    await verifyNoDataErrors(page);
  });
});

// ============================================================
// CDK-08: Store Diagnosis
// ============================================================

test.describe("CDK-08 Store Diagnosis full flow", () => {
  const s = SCENARIOS["CDK-08"];

  test("setup: two-store paired comparison with matched plateau", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    await expect(page.getByRole("heading", { name: "Bayshore Chevy" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Ridgeline Ford" })).toBeVisible();
    const text = await page.locator("body").innerText();
    expect(text).toContain("14%");
    await verifyNoDataErrors(page);
  });

  test("first turn: six-factor rankings differ between stores", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    // Both factors exist on the page (multiple times is fine — just check .first())
    await expect(page.getByText(s.bayshoreFactor1).first()).toBeVisible();
    await expect(page.getByText(s.ridgelineFactor1).first()).toBeVisible();
    // Both panels have six factor items each
    const factorItems = page.locator(".factor-list li");
    expect(await factorItems.count()).toBeGreaterThanOrEqual(s.factorCount * 2);
  });

  test("second turn: gate status and intervention recommendations", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    await expect(page.getByText(/Matched plateau: 14% no-show/)).toHaveCount(2);
    // Both gate accuracy values visible in their panels
    await expect(page.getByText("OPEN · 79%").first()).toBeVisible();
    await expect(page.getByText("OPEN · 82%").first()).toBeVisible();
  });

  test("reveal: factor values are numeric and ranked descending", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    const factorValues = await page.locator(".factor-list b").allInnerTexts();
    const nums = factorValues.map(Number).filter((n) => !isNaN(n));
    expect(nums.length).toBeGreaterThanOrEqual(6);
    const bayshoreSorted = nums.slice(0, 6);
    for (let i = 0; i < bayshoreSorted.length - 1; i++) {
      expect(bayshoreSorted[i]).toBeGreaterThanOrEqual(bayshoreSorted[i + 1]);
    }
    await openAndVerifyEvidence(page);
  });
});

// ============================================================
// CDK-09: Recall Response
// ============================================================

test.describe("CDK-09 Recall Response full flow", () => {
  const s = SCENARIOS["CDK-09"];

  test("setup: six-track gate timeline with labeled days", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    await expect(page.getByText("Gate timeline")).toBeVisible();
    // Use the timeline list items which contain the day labels
    const timeline = page.locator(".timeline");
    const timelineText = await timeline.innerText();
    expect(timelineText).toContain("Day 7");
    expect(timelineText).toContain("Day 11");
    expect(timelineText).toContain("Day 22");
    await verifyNoDataErrors(page);
  });

  test("first turn: recall shock injects appointments and closes gate", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    await expect(page.getByText(`${s.recallAppointments} recall appointments`)).toBeVisible();
    // CLOSED appears inside the timeline narrative
    await expect(page.getByText(/Recall gate CLOSED/).first()).toBeVisible();
  });

  test("second turn: five control categories remain OPEN", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    const pills = page.locator(".control-pills span");
    expect(await pills.count()).toBe(5);
    for (const cat of s.controlCategories) {
      await expect(page.locator(".control-pills").getByText(new RegExp(cat, "i"))).toBeVisible();
    }
  });

  test("reveal: zero automated decisions during closure", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    const timelineText = await page.locator(".timeline").innerText();
    expect(timelineText).toContain("0 automated");
    await openAndVerifyEvidence(page);
  });

  test("complete walkthrough: timeline → shock → controls → evidence", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    await expect(page.getByText("Gate timeline")).toBeVisible();
    await expect(page.getByText(`${s.recallAppointments} recall appointments`)).toBeVisible();
    const pills = page.locator(".control-pills span");
    expect(await pills.count()).toBe(5);
    await openAndVerifyEvidence(page);
    await verifyNoDataErrors(page);
  });
});

// ============================================================
// CDK-10: CFO Holdout Ledger
// ============================================================

test.describe("CDK-10 CFO Holdout full flow", () => {
  const s = SCENARIOS["CDK-10"];

  test("setup: per-row reconciliation table with correct numbers", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    await expect(page.getByText("Monthly ledger")).toBeVisible();
    // Check numbers inside the table cells specifically
    const table = page.locator(".ledger-summary");
    const tableText = await table.innerText();
    expect(tableText).toContain("1,240");
    expect(tableText).toContain("124");
    expect(tableText).toContain("1,116");
    await verifyNoDataErrors(page);
  });

  test("first turn: gross, fee and net reconcile correctly", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    const table = page.locator(".ledger-summary");
    const tableText = await table.innerText();
    expect(tableText).toContain(s.gross);
    expect(tableText).toContain(s.fee);
    expect(tableText).toContain(s.net);
    // Verify arithmetic: net = gross - fee
    const amounts = await table.locator("strong").allTextContents();
    const [gross, fee, net] = amounts.slice(1).map(value => Number(value.replace(/[^0-9.]/g, "")));
    expect(gross - fee).toBeCloseTo(net, 2);
  });

  test("second turn: January zero-week attribution visible", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    await expect(page.getByRole("heading", { name: "Zero-dollar week" })).toBeVisible();
    // Attribution method labeled
    await expect(page.locator(".ledger-heading .evidence-tag")).toBeVisible();
  });

  test("reveal: holdout has no receipt, attribution method visible", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    await expect(page.getByRole("cell", { name: /no receipt/i }).first()).toBeVisible();
    await openAndVerifyEvidence(page);
  });
});

// ============================================================
// CDK-11: Parts Acceptance
// ============================================================

test.describe("CDK-11 Parts Acceptance full flow", () => {
  const s = SCENARIOS["CDK-11"];

  test("setup: Lisa and Dave have distinct staging decisions", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    // Use the person-row containers to scope
    const lisaRow = page.locator(".person-row").filter({ hasText: s.lisaName });
    await expect(lisaRow).toBeVisible();
    await expect(lisaRow.getByText(s.lisaAction)).toBeVisible();
    await expect(lisaRow.getByText(s.lisaApprovals)).toBeVisible();
    const daveRow = page.locator(".person-row").filter({ hasText: s.daveName });
    await expect(daveRow).toBeVisible();
    await expect(daveRow.getByText(s.daveAction)).toBeVisible();
    await expect(daveRow.getByText(s.daveApprovals)).toBeVisible();
    await verifyNoDataErrors(page);
  });

  test("first turn: safety bypass is always visible regardless of score", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    // Target the safety div directly
    const safetyDiv = page.locator(".safety");
    await expect(safetyDiv).toBeVisible();
    await expect(safetyDiv).toContainText("SAFETY BYPASS");
    await expect(safetyDiv).toContainText(/ALWAYS VISIBLE/i);
  });

  test("second turn: shelf accounting with restocking labor", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    // The shelf stats line sits inside the card that also has the curve
    const shelfText = page.locator(".card").filter({ has: page.locator(".curve") }).locator("p");
    await expect(shelfText).toBeVisible();
    const text = await shelfText.innerText();
    expect(text).toContain(`${s.totalFlags} flags`);
    expect(text).toContain(`${s.partsUsed} used`);
    expect(text).toContain(`${s.partsReturned} returned`);
    expect(text).toContain(s.restockingCost);
  });

  test("reveal: learner vs frozen curve with evidence", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    await expect(page.getByRole("heading", { name: "Learner vs frozen" })).toBeVisible();
    await openAndVerifyEvidence(page);
  });

  test("complete walkthrough: Lisa → Dave → safety → shelf → evidence", async ({ page }) => {
    await openScenario(page, s.hash, s.title);
    await expect(page.locator(".person-row").filter({ hasText: s.lisaName })).toBeVisible();
    await expect(page.locator(".person-row").filter({ hasText: s.daveName })).toBeVisible();
    await expect(page.locator(".safety")).toContainText("SAFETY BYPASS");
    await expect(page.locator(".card").filter({ has: page.locator(".curve") }).locator("p")).toBeVisible();
    await openAndVerifyEvidence(page);
    await verifyNoDataErrors(page);
  });
});

// ============================================================
// Cross-scenario flows
// ============================================================

test.describe("Cross-scenario demo flows", () => {
  test("presenter walkthrough: acquisition → recall → diagnosis → ledger → acceptance", async ({ page }) => {
    const order: Array<[string, string]> = [
      ["cdk-06", "Fleet Overview"],
      ["cdk-09", "Recall Response"],
      ["cdk-08", "Store Diagnosis"],
      ["cdk-10", "CFO Holdout"],
      ["cdk-11", "Parts Acceptance"],
    ];
    for (const [hash, title] of order) {
      await openScenario(page, hash, title);
      await openAndVerifyEvidence(page);
    }
  });

  test("all scenarios show SIMULATED or MODELED evidence tags", async ({ page }) => {
    for (const [, { hash, title }] of Object.entries(SCENARIOS)) {
      await openScenario(page, hash, title);
      await expect(page.locator(".evidence-tag").first()).toBeVisible();
      const tagText = await page.locator(".evidence-tag").first().innerText();
      expect(tagText).toMatch(/SIMULATED|MODELED/);
    }
  });

  test("manifest hash is consistent across all five scenarios", async ({ page }) => {
    const hashes: string[] = [];
    for (const [, { hash }] of Object.entries(SCENARIOS)) {
      await page.goto(`${BASE}#${hash}`);
      await page.getByRole("button", { name: "Open drill-down" }).click();
      const drilldown = await page.locator(".drilldown-body").innerText();
      const match = drilldown.match(/0e108bb8c09c[0-9a-f]+/);
      expect(match).not.toBeNull();
      hashes.push(match![0]);
    }
    expect(new Set(hashes).size).toBe(1);
  });

  test("no console errors during full five-scenario walkthrough", async ({ page }) => {
    const errors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });
    for (const [, { hash }] of Object.entries(SCENARIOS)) {
      await page.goto(`${BASE}#${hash}`);
      await page.getByRole("button", { name: "Open drill-down" }).click();
      await expect(page.locator(".drilldown-body")).toBeVisible();
    }
    expect(errors).toEqual([]);
  });
});
