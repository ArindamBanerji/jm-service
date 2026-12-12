import { expect, test } from "@playwright/test";
import raw from "../src/data/replay.json" with { type: "json" };
import { replayScore } from "../src/replay";

test("browser replay reproduces the GAE scores for all 350 initiatives", () => {
  for (const row of raw.items) {
    const score = replayScore({ enterprise: row.enterprise, initiative_id: row.id, factors: row.factors });
    expect(score.action).toBe(row.action);
    expect(score.confidence).toBeCloseTo(row.confidence, 12);
    for (const [action, probability] of Object.entries(row.probabilities)) {
      expect(score.probabilities[action]).toBeCloseTo(probability, 12);
    }
  }
});

test("all replay screens and edited-factor decisions work without any API requests", async ({ page }) => {
  const calls: string[] = [];
  await page.route(/\/api\//, route => { calls.push(route.request().url()); return route.abort(); });
  await page.setViewportSize({ width: 400, height: 850 });
  await page.goto("/trmeric/?mode=replay");
  for (const tab of ["dashboard", "scoring", "discovery", "propagation", "evidence"]) {
    await page.locator(`nav a[href="#${tab}"]`).click();
    await expect(page.locator("header .mode")).toHaveText("REPLAY");
    if (tab === "scoring") {
      const slider = page.getByRole("slider").first();
      await slider.focus();
      await slider.press("End");
      await page.getByRole("button", { name: "Score initiative" }).click();
      await expect(page.locator(".probabilities .track")).toHaveCount(4);
      await page.getByRole("button", { name: "Verify outcome" }).click();
      await expect(page.locator(".verified")).toContainText("Local centroid shift");
    }
    if (tab === "propagation") {
      await page.getByRole("button", { name: "Stall SAP Migration" }).click();
      await expect(page.locator(".graph-node.changed")).toHaveCount(raw.stall.downstream_changed);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(400);
  }
  expect(calls).toEqual([]);
});

test("live receipts stay with their issuer when scoring falls back to replay", async ({ page }) => {
  const remote = raw.items[0];
  let scores = 0, verifies = 0;
  await page.route("**/trmeric/api/**", async route => {
    const path = new URL(route.request().url()).pathname.split("/api/")[1];
    if (path === "health") return route.fulfill({ json: { mode: "live", jm_available: true } });
    if (path === "enterprises") return route.fulfill({ json: raw.enterprises });
    if (path === "experiments/summary") return route.fulfill({ json: raw.summary });
    if (path.endsWith("/initiatives")) return route.fulfill({ json: { items: [remote], factors: raw.factors, actions: raw.actions } });
    if (path === "score" && ++scores === 1) return route.fulfill({ json: { ...remote, receipt_id: "hosted-receipt", mode: "live" } });
    if (path === "verify") { verifies++; expect(route.request().postDataJSON().receipt_id).toBe("hosted-receipt"); }
    return route.fulfill({ status: 503, json: { detail: "Unavailable" } });
  });
  await page.goto("/trmeric/?mode=live#scoring");
  await expect(page.locator("header .mode")).toHaveText("LIVE");
  await page.getByRole("button", { name: "Score initiative" }).click();
  await page.getByRole("button", { name: "Verify outcome" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.locator(".verified")).toHaveCount(0);
  await page.getByRole("button", { name: "Score initiative" }).click();
  await expect(page.locator("header .mode")).toHaveText("REPLAY");
  await page.getByRole("button", { name: "Verify outcome" }).click();
  await expect(page.locator(".verified")).toContainText("Local centroid shift");
  expect(verifies).toBe(1);
});

test("empty experiment data renders a message on each affected screen", async ({ page }) => {
  const summary = structuredClone(raw.summary);
  summary["EX-1"].series = [];
  summary["EX-5"].series = [];
  summary["EX-2"].rankings.NovaTech = [];
  const errors: string[] = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.route("**/trmeric/api/**", route => {
    const path = new URL(route.request().url()).pathname.split("/api/")[1];
    const responses: Record<string, unknown> = {
      health: { mode: "live", jm_available: true }, enterprises: raw.enterprises,
      "experiments/summary": summary, "factor-importance/NovaTech": { ranking: [] },
      "enterprises/NovaTech/initiatives": { items: [], actions: raw.actions, factors: raw.factors },
      "transfer/comparison": { series: [] },
    };
    return route.fulfill({ json: responses[path] });
  });
  await page.goto("/trmeric/?mode=live#dashboard");
  await expect(page.getByText("Accuracy series unavailable.")).toBeVisible();
  await page.locator('nav a[href="#scoring"]').click();
  await expect(page.getByText("No initiatives available for this enterprise.")).toBeVisible();
  await page.locator('nav a[href="#discovery"]').click();
  await expect(page.getByText("Factor ranking unavailable.")).toBeVisible();
  await page.locator('nav a[href="#evidence"]').click();
  await page.locator("details summary").last().click();
  await expect(page.getByText("Transfer unavailable", { exact: true })).toBeVisible();
  expect(errors).toEqual([]);
});
