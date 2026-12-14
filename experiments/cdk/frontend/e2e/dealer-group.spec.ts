import { expect, test } from "@playwright/test";
test("group mode controls local evidence and survives tab navigation", async ({
  page,
}) => {
  await page.setViewportSize({ width: 400, height: 820 });
  await page.goto("/cdk/#fleet");
  const shared = page.getByRole("radio", { name: "Shared", exact: true });
  const independent = page.getByRole("radio", { name: "Independent" });
  await expect(shared).toBeChecked();
  const aggregate = page.getByRole("region", { name: "Fleet service summary" });
  await expect(aggregate).toContainText("15,000");
  await expect(
    page.getByRole("heading", { name: "Fleet Conservation Gate · OPEN" })
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Transfer intelligence evidence" })
  ).toBeVisible();
  const requests: string[] = [];
  page.on("request", (r) => {
    if (["fetch", "xhr"].includes(r.resourceType())) requests.push(r.url());
  });
  await independent.check();
  await expect(aggregate).toHaveCount(0);
  await expect(
    page.getByRole("region", { name: "Independent learning view" })
  ).toContainText("Each store learns independently");
  await expect(page.getByRole("main")).not.toContainText(
    "Four source rooftops"
  );
  await expect(
    page.getByRole("article", { name: "New Toyota" })
  ).not.toContainText("EX-6");
  for (const dealer of [
    "Honda Dallas",
    "BMW Scottsdale",
    "Rural Chevy",
    "Ford Midsize",
    "New Toyota",
  ]) {
    const card = page.getByRole("article", { name: dealer });
    await expect(card.locator(".card-bottom")).toContainText(
      "Store gate · " + (dealer === "Rural Chevy" ? "CLOSED" : "OPEN")
    );
    await expect(card.getByRole("row", { name: /Show rate/ })).toBeVisible();
  }
  await page.getByRole("combobox", {name: "Screen"}).selectOption("evidence");
  await page.getByRole("combobox", {name: "Screen"}).selectOption("fleet");
  await expect(independent).toBeChecked();
  await shared.check();
  await expect(aggregate).toBeVisible();
  await page.getByLabel("About dealer group learning").click();
  await expect(page.getByText(/OEM-specific configurations/)).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth)
  ).toBeLessThanOrEqual(400);
  expect(requests).toEqual([]);
});
