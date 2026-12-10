import { expect, test } from "@playwright/test";
test("CDK's measurement question and attributed benchmarks fit a phone", async ({
  page,
}) => {
  await page.setViewportSize({ width: 400, height: 820 });
  await page.goto("/cdk/#gap");
  const stats = page.getByRole("region", { name: "Industry benchmarks" });
  for (const value of ["20–24%", "$1M+", "~85%"])
    await expect(stats).toContainText(value);
  for (const name of ["Today’s AIVA", "AIVA + JM"])
    await expect(
      page.getByRole("heading", { name, exact: true })
    ).toBeVisible();
  await expect(page.locator("blockquote")).toContainText(
    "How will we measure success?"
  );
  const links = page.locator("main a[href^='https://']");
  expect(await links.count()).toBeGreaterThanOrEqual(8);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth)
  ).toBeLessThanOrEqual(400);
});
