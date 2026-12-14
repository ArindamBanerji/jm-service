import { expect, test } from "../../experiments/cdk/frontend/node_modules/@playwright/test";

test("top-level tabs visit all six demo screens", async ({ page }) => {
  await page.goto("#fleet");
  const tabs = page.getByRole("tab");
  for (const [index, label] of [
    "Fleet Overview",
    "Fixed Ops",
    "Evidence",
    "Transfer",
    "Recall",
    "Ledger",
  ].entries()) {
    await page.getByRole("tab", { name: label }).click();
    await expect(page).toHaveURL(new RegExp(`#${["fleet", "fixedops", "evidence", "transfer", "recall", "ledger"][index]}$`));
    await expect(tabs.nth(index)).toHaveAttribute("aria-selected", "true");
  }
});

test("arrow keys move focus and selection through the tab list", async ({ page }) => {
  await page.goto("#fleet");
  await page.getByRole("tab", { name: "Fleet Overview" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page).toHaveURL(/#fixedops$/);
  await expect(page.getByRole("tab", { name: "Fixed Ops" })).toBeFocused();
  await page.keyboard.press("ArrowLeft");
  await expect(page).toHaveURL(/#fleet$/);
});

test("each top-level hash opens its matching screen", async ({ page }) => {
  const routes = [
    ["fleet", "Five Fictional Dealerships"],
    ["fixedops", "Fleet Overview"],
    ["evidence", "Evidence & Methodology"],
    ["transfer", "Day 1 Readiness"],
    ["recall", "Recall Response"],
    ["ledger", "What the month owes you"],
  ];
  for (const [hash, heading] of routes) {
    const deepLink = await page.context().newPage();
    await deepLink.goto(`/cdk/#${hash}`);
    await expect(deepLink.getByRole("main")).toContainText(heading);
    await deepLink.close();
  }
});

test("mobile viewport offers the screen selector with every destination", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("#fleet");
  await expect(page.getByRole("tablist")).toBeHidden();
  const select = page.getByLabel("Screen", { exact: true });
  await expect(select).toBeVisible();
  await expect(select.locator("option")).toHaveCount(6);
  await select.selectOption("ledger");
  await expect(page).toHaveURL(/#ledger$/);
});

test("dark mode uses theme variables for screen colors", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("#fleet");
  const palette = await page.evaluate(() => {
    const body = getComputedStyle(document.body);
    const root = getComputedStyle(document.documentElement);
    const hardcoded: string[] = [];
    for (const sheet of Array.from(document.styleSheets)) {
      for (const rule of Array.from(sheet.cssRules)) {
        if (!(rule instanceof CSSStyleRule)) continue;
        for (const property of Array.from(rule.style)) {
          if (property.startsWith("--")) continue;
          if (/^#[\da-f]{3,8}$/i.test(rule.style.getPropertyValue(property).trim())) {
            hardcoded.push(`${rule.selectorText} ${property}`);
          }
        }
      }
    }
    return {
      scheme: root.colorScheme,
      background: body.backgroundColor,
      ink: body.color,
      hardcoded,
    };
  });
  expect(palette.scheme).toContain("dark");
  expect(palette.background).not.toBe("rgba(0, 0, 0, 0)");
  expect(palette.ink).not.toBe(palette.background);
  expect(palette.hardcoded).toEqual([]);
});

test("the demo loads without external network requests", async ({ page, baseURL }) => {
  const external: string[] = [];
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== new URL(baseURL!).origin) {
      external.push(url.href);
      await route.abort();
      return;
    }
    await route.continue();
  });
  await page.goto("#fleet");
  for (const screen of ["fixedops", "evidence", "transfer", "recall", "ledger"]) {
    await page.goto(`#${screen}`);
    await expect(page.getByRole("main")).not.toBeEmpty();
  }
  const scripts = await page.locator("script[src]").evaluateAll((items) =>
    Promise.all(items.map(async (item) => {
      const response = await fetch((item as HTMLScriptElement).src);
      return response.text();
    }))
  );
  expect(scripts.join("\n")).not.toMatch(/localhost|dlj\.dakshineshwari|api\.typesafe/i);
  expect(external).toEqual([]);
});

for (const width of [375, 768, 1440]) {
  test(`each screen fits a ${width}px viewport with accessible controls`, async ({page}) => {
    await page.setViewportSize({ width, height: 900 });
    for (const hash of ["fleet", "fixed-ops", "evidence", "transfer", "recall", "ledger"]) {
      await page.goto("#" + hash);
      const main = page.getByRole("main");
      await expect(main.locator("table:visible, .card:visible").first()).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth), hash).toBeLessThanOrEqual(width);
      for (const image of await main.locator("img").all()) await expect(image).toHaveAttribute("alt", /.+/);
      for (const button of await main.getByRole("button").all()) await expect(button).toHaveAccessibleName(/.+/);
    }
  });
}
