import { test, expect } from "@playwright/test";
test("dark canvas before JavaScript and readable text after rendering", async ({
  page,
}) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.route("**/*.js", (route) => route.abort());
  await page.goto("/cdk/");
  expect(
    await page
      .locator("html")
      .evaluate((e) => getComputedStyle(e).backgroundColor)
  ).toBe("rgb(16, 25, 34)");
  await page.unroute("**/*.js");
  await page.reload();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  for (const route of ["gap", "fleet", "live", "transfer", "evidence"]) {
    await page.setViewportSize({ width: 400, height: 820 });
    await page.goto("/cdk/#" + route);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth)
    ).toBeLessThanOrEqual(400);
    const contrast = await page
      .locator(".card")
      .first()
      .evaluate((el) => {
        function light(color: string) {
          const rgb = color
            .match(/\d+/g)!
            .map((n) => Number(n) / 255)
            .map((n) =>
              n <= 0.04045 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4
            );
          return rgb[0] * 0.2126 + rgb[1] * 0.7152 + rgb[2] * 0.0722;
        }
        return (
          (light(getComputedStyle(el).color) + 0.05) /
          (light(getComputedStyle(el).backgroundColor) + 0.05)
        );
      });
    expect(contrast).toBeGreaterThan(4.5);
  }
});
