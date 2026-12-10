import { expect, test } from "@playwright/test";

for (const width of [1200, 400]) {
  test(
    "DMS and AIVA flow at " + width + "px in dark mode",
    async ({ page }) => {
      await page.setViewportSize({ width, height: 840 });
      await page.emulateMedia({ colorScheme: "dark" });
      await page.goto("/cdk/#gap");
      const section = page.getByRole("region", { name: "How It Connects" });
      const svg = section.getByRole("img");
      await expect(svg).toBeVisible();
      for (const step of [
        "CDK Scheduler",
        "Factor extraction",
        "JM Score",
        "JM Response",
        "AIVA displays slot",
        "Customer confirms",
        "RO opened in DMS",
        "JM Verify",
        "Centroid updates",
        "Next recommendation",
      ]) {
        await expect(svg.getByText(step, { exact: true })).toBeVisible();
      }
      await expect(section).toContainText("One webhook in, one webhook out");
      const nodes = await svg.locator("g").evaluateAll((nodes) =>
        nodes.map((n) => {
          const b = n.getBoundingClientRect();
          return { x: b.x, y: b.y };
        })
      );
      if (width === 400) {
        expect(
          nodes.every(
            (p, i) => p.x === nodes[0].x && (i === 0 || p.y > nodes[i - 1].y)
          )
        ).toBeTruthy();
        expect(
          await page.evaluate(() => document.documentElement.scrollWidth)
        ).toBeLessThanOrEqual(width);
      } else {
        expect(nodes[0].y).toBe(nodes[1].y);
      }
      const colors = await svg.evaluate((el) => [
        getComputedStyle(el.querySelector("rect")!).fill,
        getComputedStyle(el.querySelector(".flow-name")!).fill,
        getComputedStyle(el.querySelector("line")!).stroke,
      ]);
      expect(new Set(colors).size).toBe(3);
      expect(colors).not.toContain("none");
      const predictive = page.getByRole("region", {
        name: "Complementary to Predictive Service",
      });
      await expect(predictive.getByRole("link")).toHaveAttribute(
        "href",
        /^https:\/\/www\.cdkglobal\.com\//
      );
    }
  );
}
