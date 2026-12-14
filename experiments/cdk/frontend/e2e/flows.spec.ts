import { expect, test } from "@playwright/test";

const nav = (page: import("@playwright/test").Page) =>
  page.getByRole("navigation", { name: "Demo screens" });

async function openFleet(page: import("@playwright/test").Page) {
  await page.goto("/cdk/#fleet");
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    "Five Fictional Dealerships"
  );
}

async function scoreReplay(
  page: import("@playwright/test").Page,
  dealer = "honda_dallas"
) {
  await page.getByRole("link", { name: "Live Scoring" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    "Score an Appointment"
  );
  await page
    .getByRole("combobox", { name: "Source", exact: true })
    .selectOption("replay");
  await page
    .getByRole("combobox", { name: "Dealer", exact: true })
    .selectOption(dealer);
  const slider = page.getByRole("slider", { name: "prior show rate" });
  await slider.focus();
  await slider.press("ArrowLeft");
  await page.getByRole("button", { name: "Score", exact: true }).click();
  await expect(page.getByRole("heading", { name: /morning|afternoon|next day/i })).toBeVisible();
  await expect(page.locator(".live-output")).toContainText(/confidence/i);
}

test("score to fleet reflects the scored dealer", async ({ page }) => {
  await page.goto("/cdk/#live");
  await scoreReplay(page, "bmw_scottsdale");
  await nav(page).getByRole("tab", { name: "Fleet Overview" }).click();
  await expect(page.getByRole("article", { name: "BMW Scottsdale" })).toBeVisible();
  await expect(page.getByRole("article", { name: "BMW Scottsdale" })).toContainText(
    "BMW Scottsdale"
  );
});

test("dealer drill-down carries the selected rooftop across screens", async ({
  page,
}) => {
  await openFleet(page);
  const dealer = page.getByRole("article", { name: "Honda Dallas" });
  await expect(dealer).toBeVisible();
  await expect(dealer.locator("h3")).toHaveText("Honda Dallas");
  await scoreReplay(page, "honda_dallas");
  await nav(page).getByRole("tab", { name: "Transfer" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    "Day 1 Readiness"
  );
  await expect(page.getByRole("heading", { name: "New Toyota learning curve" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Transfer and cold-start control" })).toBeVisible();
});

test("evidence FAQ questions contain real charts or tables", async ({ page }) => {
  await page.goto("/cdk/#evidence");
  const entries = page.getByRole("region", {name: "Experiment questions"}).locator("details");
  await expect(entries).toHaveCount(8);
  for (const entry of await entries.all()) {
    if (!(await entry.evaluate((node) => (node as HTMLDetailsElement).open))) {
      await entry.locator("summary").click();
    }
    await expect(entry.locator(".evidence-body")).toContainText(/\S+/);
    expect(await entry.locator("table, img, .chart").count()).toBeGreaterThan(0);
  }
  await nav(page).getByRole("tab", { name: "Fleet Overview" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    "Five Fictional Dealerships"
  );
});

test("full demo walkthrough keeps state after scoring", async ({ page }) => {
  await openFleet(page);
  await expect(page.locator("article[aria-label]")).toHaveCount(5);
  await scoreReplay(page);
  await nav(page).getByRole("tab", { name: "Transfer" }).click();
  await expect(page.getByText("Transfer", { exact: true }).first()).toBeVisible();
  await nav(page).getByRole("tab", { name: "Evidence" }).click();
  const first = page.getByRole("region", {name: "Experiment questions"}).locator("details").first();
  if (!(await first.evaluate((node) => (node as HTMLDetailsElement).open))) {
    await first.locator("summary").click();
  }
  await expect(first.locator(".evidence-body")).toBeVisible();
  await nav(page).getByRole("tab", { name: "Fleet Overview" }).click();
  await expect(page.locator("article[aria-label]")).toHaveCount(5);
});

test("dark mode remains readable across CDK screens", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  for (const screen of ["fleet", "live", "transfer", "evidence", "gap"]) {
    await page.goto("/cdk/#" + screen);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect
      .poll(() => page.evaluate(() => getComputedStyle(document.documentElement).colorScheme))
      .toContain("dark");
  }
});

test("CDK screens remain usable at 400 pixels", async ({ page }) => {
  await page.setViewportSize({ width: 400, height: 812 });
  for (const screen of ["fleet", "live", "transfer", "evidence", "gap"]) {
    await page.goto("/cdk/#" + screen);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(400);
    await expect(nav(page).getByRole("combobox")).toBeVisible();
  }
});
