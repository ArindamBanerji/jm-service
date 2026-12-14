import { test, expect } from "@playwright/test";

const scenarios = [
  ["cdk-06", "Fleet Overview", "Fleet"],
  ["cdk-08", "Store Diagnosis", "Diagnosis"],
  ["cdk-09", "Recall Response", "Recall"],
  ["cdk-10", "CFO Holdout", "Ledger"],
  ["cdk-11", "Parts Acceptance", "Parts"],
] as const;

test("cold load renders the replay demo within three seconds", async ({ page }) => {
  const start = Date.now();
  await page.goto("/cdk/");
  await expect(page.getByRole("tab", { name: "Fleet Overview" })).toBeVisible();
  expect(Date.now() - start).toBeLessThan(3000);
});

test("all five fixed-operations screens have populated panels", async ({ page }) => {
  for (const [hash, heading] of scenarios) {
    await page.goto(`/cdk/#${hash}`);
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
    await expect(page.getByText("REPLAY MODE")).toBeVisible();
    const text = await page.locator("main").innerText();
    expect(text).not.toMatch(/\b(undefined|NaN|loading)\b/i);
  }
});

test("scenario navigation visits all five screens", async ({ page }) => {
  await page.goto("/cdk/#cdk-06");
  for (const [hash, heading, navLabel] of scenarios) {
    await page.getByRole("link", { name: navLabel, exact: true }).click();
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
  }
});

test("every evidence drill-down exposes envelope numbers", async ({ page }) => {
  for (const [hash] of scenarios) {
    await page.goto(`/cdk/#${hash}`);
    await page.getByRole("button", { name: "Open drill-down" }).click();
    await expect(page.getByText("D01-D04 fixed-ops envelope")).toBeVisible();
    await expect(page.getByText(/0e108bb8c09c/)).toBeVisible();
  }
});

test("dark mode renders every screen", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  for (const [hash, heading] of scenarios) {
    await page.goto(`/cdk/#${hash}`);
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
    await expect(page.getByText("REPLAY MODE")).toBeVisible();
  }
});

test("all screens fit a 400px viewport without horizontal scrolling", async ({ page }) => {
  await page.setViewportSize({ width: 400, height: 800 });
  for (const [hash] of scenarios) {
    await page.goto(`/cdk/#${hash}`);
    const layout = await page.evaluate(() => ({ width: document.documentElement.scrollWidth, viewport: window.innerWidth, overflowing: [...document.querySelectorAll<HTMLElement>("*")].filter((element) => element.scrollWidth > window.innerWidth + 1 || element.getBoundingClientRect().right > window.innerWidth + 1).slice(-12).map((element) => `${element.tagName}.${element.className}:${element.scrollWidth}:${element.getBoundingClientRect().right}`) }));
    expect(layout.width <= layout.viewport + 1, `${hash} ${JSON.stringify(layout)}`).toBe(true);
  }
});

test("replay remains usable with external requests blocked", async ({ page, baseURL }) => {
  await page.route("**/*", async (route) => {
    const url = route.request().url();
    if (new URL(url).origin === baseURL) await route.continue();
    else await route.abort();
  });
  for (const [hash, heading] of scenarios) {
    await page.goto(`/cdk/#${hash}`);
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
  }
});

test("navigation produces no console errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (message) => { if (message.type() === "error") errors.push(message.text()); });
  for (const [hash] of scenarios) {
    await page.goto(`/cdk/#${hash}`);
    await page.getByRole("button", { name: "Open drill-down" }).click();
  }
  expect(errors).toEqual([]);
});

test("captures light and dark visual QA screenshots for all five screens", async ({ page }, testInfo) => {
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    for (const [hash] of scenarios) {
      await page.goto(`/cdk/#${hash}`);
      await expect(page.getByText("REPLAY MODE")).toBeVisible();
      await page.screenshot({ path: testInfo.outputPath(`${scheme}-${hash}.png`), fullPage: true });
    }
  }
});

