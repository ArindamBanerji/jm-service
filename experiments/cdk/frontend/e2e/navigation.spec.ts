import { test, expect } from "@playwright/test";
test("default hash, navigation and browser history", async ({ page }) => {
  await page.goto("/cdk/");
  await expect(page.getByRole("tab", { name: "Fleet Overview" })).toHaveAttribute("aria-selected", "true");
  const nav = page.getByRole("navigation", { name: "Demo screens" });
  await expect(nav.getByRole("tab")).toHaveCount(6);
  for (const label of ["Fixed Ops", "Recall", "Ledger", "Fleet Overview"]) {
    await nav.getByRole("tab", { name: label }).click();
    await expect(nav.getByRole("tab", { name: label })).toHaveAttribute(
      "aria-current",
      "page"
    );
  }
  await nav.getByRole("tab", { name: "Transfer" }).click();
  await expect(page).toHaveURL(/#transfer$/);
  await nav.getByRole("tab", { name: "Evidence" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Evidence & Methodology"
  );
  await page.goBack();
  await expect(nav.getByRole("tab", { name: "Transfer" })).toHaveAttribute(
    "aria-current",
    "page"
  );
  await page.goForward();
  await expect(nav.getByRole("tab", { name: "Evidence" })).toHaveAttribute(
    "aria-current",
    "page"
  );
});
for (const [id, title] of [
  ["gap", "AIVA Schedules"],
  ["fleet", "Five Fictional Dealerships"],
  ["live", "Score an Appointment"],
  ["transfer", "Day 1 Readiness"],
  ["evidence", "Evidence & Methodology"],
  ["screen3", "Day 1 Readiness"],
  ["screen4", "Evidence & Methodology"],
]) {
  test("reload deep link " + id, async ({ page }) => {
    await page.goto("/cdk/#" + id);
    await page.reload();
    await expect(page.getByRole("heading", { level: 1 })).toContainText(title);
  });
}
