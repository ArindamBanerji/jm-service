import { test, expect } from "@playwright/test";
import { open, capture } from "./helpers";
test("test_factor_sliders_render", async ({ page }) => {
  await open(page, "scoring");
  await expect(page.getByRole("slider")).toHaveCount(6);
  await page.getByLabel("Selected enterprise").selectOption("FieldForce");
  await expect(
    page.getByRole("combobox", { name: "Initiative", exact: true })
  ).toHaveValue(/^TRM-FF-/);
});
test("test_score_button_returns_result", async ({ page }) => {
  await open(page, "scoring");
  await page.getByRole("button", { name: "Score initiative" }).click();
  await expect(page.locator(".probabilities .track")).toHaveCount(4);
  await page.getByRole("button", { name: "Verify outcome" }).click();
  await expect(page.locator(".verified")).toContainText("Local centroid shift");
  await expect(page.locator(".history .mode")).toHaveCount(1);
  await capture(page, "02-live-scoring");
});
test("test_mode_badge_visible", async ({ page }) => {
  await open(page, "scoring");
  await expect(page.locator("main .mode").first()).toHaveText("REPLAY");
});
