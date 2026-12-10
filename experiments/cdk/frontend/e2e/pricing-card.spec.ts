import { expect, test } from "@playwright/test";
test("illustrative pilot terms and inquiry at phone width", async ({
  page,
}) => {
  await page.setViewportSize({ width: 400, height: 800 });
  await page.goto("/cdk/#evidence");
  const card = page.getByRole("region", { name: "Pilot Pricing" });
  await expect(card).toBeVisible();
  await expect(card).toHaveCSS("border-inline-start-width", "4px");
  for (const term of [
    "$149/mo",
    "2,000",
    "$0.02",
    "3 rooftops × 90 days",
    "illustrative",
    "weekly accuracy report",
  ]) {
    await expect(card).toContainText(term);
  }
  await expect(
    card.getByRole("link", { name: "Start a 90-Day Pilot" })
  ).toHaveAttribute(
    "href",
    "mailto:banerji.arindam@gmail.com?subject=CDK%20JM%20Pilot%20Inquiry"
  );
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth)
  ).toBeLessThanOrEqual(400);
});
