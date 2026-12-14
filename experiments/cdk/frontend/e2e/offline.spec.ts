import { test, expect } from "@playwright/test";
test("all screens work with external requests blocked", async ({
  page,
  baseURL,
}) => {
  const failures: string[] = [];
  page.on("requestfailed", (r) => failures.push(r.url()));
  page.on("console", (m) => {
    if (m.type() === "error") failures.push(m.text());
  });
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.origin === baseURL && !url.pathname.startsWith("/cdk/live/"))
      return route.continue();
    failures.push(route.request().url());
    return route.abort();
  });
  await page.goto("/cdk/");
  for (const label of [
    "The Gap",
    "Fleet Overview",
    "Live Scoring",
    "Transfer",
    "Evidence",
  ]) {
    await page.getByRole(["The Gap", "Live Scoring"].includes(label) ? "link" : "tab", { name: label, exact: true }).click();
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    if (label === "Live Scoring") {
      await page.getByRole("button", { name: "Score", exact: true }).click();
      await page.getByRole("button", { name: "Customer showed up" }).click();
      await expect(
        page.getByText("REPLAY MODE", { exact: true })
      ).toBeVisible();
      await expect(page.locator(".live-output")).toContainText("CONFIRM");
    } else if (["Fleet Overview", "Transfer", "Evidence"].includes(label)) {
      await expect(page.getByRole("table").first()).toBeVisible();
    }
    if (label === "Evidence") {
      for (const entry of await page.locator("details").all()) {
        if ((await entry.getAttribute("open")) === null)
          await entry.locator("summary").click();
      }
    }
    for (const img of await page.locator("img").all())
      await expect
        .poll(() => img.evaluate((e) => (e as HTMLImageElement).naturalWidth))
        .toBeGreaterThan(0);
  }
  expect(failures).toEqual([]);
});
