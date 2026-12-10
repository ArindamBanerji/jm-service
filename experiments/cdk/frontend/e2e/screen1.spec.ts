import { test, expect } from "@playwright/test";

test("five dealer cards show measured results, learning gates and transfer status", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (msg) => {
    if (msg.type() === "error") errors.push(msg.text());
  });
  await page.goto("/cdk/#screen1");
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    "Five Fictional Dealerships"
  );
  for (const name of [
    "Honda Dallas",
    "BMW Scottsdale",
    "Rural Chevy",
    "Ford Midsize",
    "New Toyota",
  ]) {
    const card = page.getByRole("article", { name });
    await expect(card.getByRole("row", { name: /Show rate/ })).toContainText(
      /\d+\.\d%/
    );
    await expect(card.locator(".card-bottom")).toContainText(/OPEN|CLOSED/);
    await card.locator("summary").click();
    await expect(
      card
        .getByRole("table", {
          name: "Experiment volumes and conservation gates",
        })
        .getByRole("row")
    ).toHaveCount(9);
  }
  await expect(page.getByText(/Transfer target — held out/)).toBeVisible();
  expect(errors).toEqual([]);
});
test("dealer cards stack at 400px without horizontal scrolling", async ({
  page,
}) => {
  await page.setViewportSize({ width: 400, height: 820 });
  await page.goto("/cdk/#screen1");
  const cards = page.getByRole("article");
  const first = await cards.nth(0).boundingBox(),
    second = await cards.nth(1).boundingBox();
  expect(second!.x).toBe(first!.x);
  expect(second!.y).toBeGreaterThanOrEqual(first!.y + first!.height);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth)
  ).toBeLessThanOrEqual(400);
});
