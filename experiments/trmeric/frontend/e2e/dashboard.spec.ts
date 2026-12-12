import { test, expect } from "@playwright/test";
import { open, capture } from "./helpers";
test("test_three_enterprise_cards_visible", async ({ page }) => {
  await open(page, "dashboard");
  await expect(page.locator(".enterprise")).toHaveCount(3);
  await page.getByRole("button", { name: "Open GreenScale portfolio" }).click();
  await expect(
    page.getByRole("heading", { name: "Live scoring" })
  ).toBeVisible();
  await expect(page.getByLabel("Selected enterprise")).toHaveValue(
    "GreenScale"
  );
});
test("test_gate_status_badge_present", async ({ page }) => {
  await open(page, "dashboard");
  await expect(page.locator(".enterprise .gate")).toHaveCount(3);
  await expect(page.locator(".enterprise").first()).toContainText(
    "Conservation gates"
  );
});
test("test_tango_integration_badge", async ({ page }) => {
  await open(page, "dashboard");
  await expect(page.locator(".tango")).toHaveCount(3);
  await expect(page.locator(".tango").first()).toContainText(
    /JM confidence.*%/
  );
  await capture(page, "01-portfolio-dashboard");
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator(".enterprise").first()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
