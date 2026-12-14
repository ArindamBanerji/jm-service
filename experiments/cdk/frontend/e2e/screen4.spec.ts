import { gunzipSync } from "node:zlib";
import { test, expect } from "@playwright/test";
test("all eight evidence entries carry numbers, a genuine series download and a working chart", async ({
  page,
  request,
}) => {
  await page.goto("/cdk/#screen4");
  const entries = page.getByRole("region", {name: "Experiment questions"}).locator("details");
  await expect(entries).toHaveCount(8);
  for (let i = 0; i < 8; i++) {
    const entry = entries.nth(i);
    if ((await entry.getAttribute("open")) === null)
      await entry.locator("summary").click();
    await expect(entry.locator("summary")).toContainText("EX-" + (i + 1));
    await expect(entry.getByRole("table")).toContainText(/\d+\.\d/);
    await expect(entry).toContainText("Caveat");
    const href = await entry
      .getByRole("link", { name: "Download series.json" })
      .getAttribute("href");
    const response = await request.get(href!);
    expect(response.ok()).toBe(true);
    const bytes = await response.body();
    const decoded = bytes[0] === 0x1f && bytes[1] === 0x8b ? gunzipSync(bytes) : bytes;
    const data = JSON.parse(decoded.toString("utf8"));
    expect(Object.keys(data).length).toBeGreaterThan(1);
    expect(data.experiment ?? data.parts.experiment).toBe("EX-" + (i + 1));
    await expect
      .poll(() =>
        entry
          .locator("img")
          .evaluate((el) => (el as HTMLImageElement).naturalWidth)
      )
      .toBeGreaterThan(0);
  }
});
