import { expect, test } from "@playwright/test";
import { open } from "./helpers";

async function score(page: import("@playwright/test").Page) {
  await page.getByRole("slider").first().press("End");
  await page.getByRole("button", { name: "Score initiative" }).click();
  await expect(page.locator(".result h3")).toBeVisible();
  await expect(page.locator(".result")).toContainText(/confidence/i);
}

test("enterprise selection propagates across scoring, discovery, and propagation", async ({
  page,
}) => {
  await open(page, "dashboard");
  await page.getByRole("button", { name: "Open NovaTech portfolio" }).click();
  await expect(page).toHaveURL(/#scoring$/);
  await expect(page.getByRole("combobox", { name: "Selected enterprise" })).toHaveValue(
    "NovaTech"
  );
  await expect(page.getByRole("combobox", { name: "Initiative" })).toHaveValue(
    /^TRM-NT-/
  );
  await page.getByRole("link", { name: "Factor discovery" }).click();
  await expect(page.getByRole("heading", { name: "NovaTech" })).toBeVisible();
  await expect(page.locator(".rank-panel.selected")).toContainText(
    "Technical risk"
  );
  await page.getByRole("link", { name: "Propagation" }).click();
  await expect(page.getByText("Simulated — JM v3 Roadmap")).toBeVisible();
  await expect(page.locator("svg [data-node]")).toHaveCount(15);
});

test("score verify and factor discovery preserve learned evidence", async ({
  page,
}) => {
  await open(page, "scoring");
  await page.getByRole("combobox", { name: "Selected enterprise" }).selectOption(
    "GreenScale"
  );
  await expect(page.getByRole("combobox", { name: "Initiative" })).toHaveValue(
    /^TRM-GS-/
  );
  await score(page);
  await page.getByRole("button", { name: "Verify outcome" }).click();
  await expect(page.locator(".verified")).toContainText(
    /Local centroid shift|Outcome recorded/
  );
  await page.getByRole("link", { name: "Factor discovery" }).click();
  await expect(page.locator(".rank-panel.selected .rank-chart")).toBeVisible();
  await expect(page.locator(".rank-panel.selected")).toContainText(
    "Sponsor engagement"
  );
});

test("propagation stall updates downstream actions and dashboard gates", async ({
  page,
}) => {
  await open(page, "propagation");
  await expect(page.getByText("Simulated — JM v3 Roadmap")).toBeVisible();
  await page.getByRole("button", { name: "Stall SAP Migration" }).click();
  await expect(page.locator(".graph-node.changed").first()).toBeVisible();
  await expect(page.locator("tbody .changed-text").first()).toBeVisible();
  await page.getByRole("link", { name: "Portfolio dashboard" }).click();
  await expect(page.locator(".enterprise .gate")).toHaveCount(3);
});

test("full Trmeric walkthrough scores, stalls, answers FAQs, and returns home", async ({
  page,
}) => {
  await open(page, "dashboard");
  await expect(page.locator(".enterprise")).toHaveCount(3);
  await page.getByRole("button", { name: "Open NovaTech portfolio" }).click();
  await score(page);
  await page.getByRole("link", { name: "Factor discovery" }).click();
  await expect(page.locator(".rank-panel")).toHaveCount(3);
  await page.getByRole("link", { name: "Propagation" }).click();
  await page.getByRole("button", { name: "Stall SAP Migration" }).click();
  await expect(page.locator(".graph-node.changed")).toHaveCount(3);
  await page.getByRole("link", { name: "Evidence FAQ" }).click();
  const entries = page.locator(".faq details");
  await expect(entries).toHaveCount(5);
  for (const entry of await entries.all()) {
    if (!(await entry.evaluate((node) => (node as HTMLDetailsElement).open))) {
      await entry.locator("summary").click();
    }
    await expect(entry.locator(".answer-value")).toBeVisible();
  }
  await expect(page.locator(".pricing")).toContainText("$0.02");
  await page.getByRole("link", { name: "Portfolio dashboard" }).click();
  await expect(page.locator(".enterprise")).toHaveCount(3);
});

test("Trmeric evidence FAQ has five non-placeholder answers", async ({ page }) => {
  await open(page, "evidence");
  const entries = page.locator(".faq details");
  await expect(entries).toHaveCount(5);
  for (const entry of await entries.all()) {
    if (!(await entry.evaluate((node) => (node as HTMLDetailsElement).open))) {
      await entry.locator("summary").click();
    }
    await expect(entry.locator(".answer")).not.toContainText("placeholder");
    await expect(entry.locator(".answer")).toContainText(/\S+/);
  }
  await expect(page.locator(".pricing")).toContainText("$0.02");
});

test("Trmeric screens remain usable at 400 pixels", async ({ page }) => {
  await page.setViewportSize({ width: 400, height: 812 });
  for (const screen of ["dashboard", "scoring", "discovery", "propagation", "evidence"]) {
    await open(page, screen);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(400);
    await expect(page.getByRole("navigation", { name: "Portfolio screens" }).getByRole("link").first()).toBeVisible();
  }
});
