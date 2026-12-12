import { test, expect } from "@playwright/test";
import { open, capture } from "./helpers";
test("test_factor_ranking_charts_render", async ({ page }) => {
  await open(page, "discovery");
  await expect(page.locator(".rank-chart .recharts-surface")).toHaveCount(3);
  await expect(page.locator(".rank-leader").first()).toContainText(
    "Technical risk"
  );
});
test("test_three_enterprises_side_by_side", async ({ page }) => {
  await open(page, "discovery");
  const cards = page.locator(".rank-panel");
  await expect(cards).toHaveCount(3);
  const boxes = await cards.evaluateAll((els) =>
    els.map((e) => e.getBoundingClientRect().top)
  );
  expect(new Set(boxes).size).toBe(1);
  await expect(cards.nth(1)).toContainText("Sponsor engagement");
  await expect(cards.nth(2)).toContainText("Resource availability");
  await capture(page, "03-factor-discovery");
});
