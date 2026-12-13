/**
 * CDK Fixed Operations — Screenshot Capture for Review
 *
 * Captures full-page screenshots of every scenario in both light and dark mode,
 * plus key drill-down states. Output: experiments/cdk/frontend/screenshots/
 */
import { test, expect } from "@playwright/test";

const SCENARIOS = [
  { hash: "cdk-06", name: "fleet-overview" },
  { hash: "cdk-08", name: "store-diagnosis" },
  { hash: "cdk-09", name: "recall-response" },
  { hash: "cdk-10", name: "cfo-holdout" },
  { hash: "cdk-11", name: "parts-acceptance" },
] as const;

const SCREENSHOT_DIR = "screenshots";

test.describe("Screenshot capture — desktop light", () => {
  test.use({ viewport: { width: 1280, height: 900 } });

  for (const { hash, name } of SCENARIOS) {
    test(`${name} — desktop light`, async ({ page }) => {
      await page.goto(`/cdk/#${hash}`);
      await expect(page.getByText("REPLAY MODE")).toBeVisible();
      await page.screenshot({
        path: `${SCREENSHOT_DIR}/desktop-light-${name}.png`,
        fullPage: true,
      });
    });

    test(`${name} — desktop light drilldown`, async ({ page }) => {
      await page.goto(`/cdk/#${hash}`);
      await expect(page.getByText("REPLAY MODE")).toBeVisible();
      await page.getByRole("button", { name: "Open drill-down" }).click();
      await expect(page.getByText("D01-D04")).toBeVisible();
      await page.screenshot({
        path: `${SCREENSHOT_DIR}/desktop-light-${name}-drilldown.png`,
        fullPage: true,
      });
    });
  }
});

test.describe("Screenshot capture — desktop dark", () => {
  test.use({ viewport: { width: 1280, height: 900 }, colorScheme: "dark" });

  for (const { hash, name } of SCENARIOS) {
    test(`${name} — desktop dark`, async ({ page }) => {
      await page.goto(`/cdk/#${hash}`);
      await expect(page.getByText("REPLAY MODE")).toBeVisible();
      await page.screenshot({
        path: `${SCREENSHOT_DIR}/desktop-dark-${name}.png`,
        fullPage: true,
      });
    });
  }
});

test.describe("Screenshot capture — mobile 400px", () => {
  test.use({ viewport: { width: 400, height: 812 } });

  for (const { hash, name } of SCENARIOS) {
    test(`${name} — mobile 400px`, async ({ page }) => {
      await page.goto(`/cdk/#${hash}`);
      await expect(page.getByText("REPLAY MODE")).toBeVisible();
      await page.screenshot({
        path: `${SCREENSHOT_DIR}/mobile-${name}.png`,
        fullPage: true,
      });
    });
  }
});
