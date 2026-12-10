import { test, expect } from "@playwright/test";
test("default hash, navigation and browser history", async ({ page }) => {
  await page.goto("/cdk/");
  await expect(page).toHaveURL(/#gap$/);
  const nav = page.getByRole("navigation");
  await expect(nav.getByRole("link")).toHaveCount(5);
  for (const label of ["Five Rooftops", "Live Scoring", "The Gap"]) {
    await nav.getByRole("link", { name: label }).click();
    await expect(nav.getByRole("link", { name: label })).toHaveAttribute(
      "aria-current",
      "page"
    );
  }
  await nav.getByText("Transfer").click();
  await expect(page).toHaveURL(/#transfer$/);
  await nav.getByText("Evidence").click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Evidence & Methodology"
  );
  await page.goBack();
  await expect(nav.getByText("Transfer")).toHaveAttribute(
    "aria-current",
    "page"
  );
  await page.goForward();
  await expect(nav.getByText("Evidence")).toHaveAttribute(
    "aria-current",
    "page"
  );
});
for (const [id, title] of [
  ["gap", "AIVA Schedules"],
  ["fleet", "Five Fictional Dealerships"],
  ["live", "Score an Appointment"],
  ["transfer", "New Store Onboarding"],
  ["evidence", "Evidence & Methodology"],
  ["screen3", "New Store Onboarding"],
  ["screen4", "Evidence & Methodology"],
]) {
  test("reload deep link " + id, async ({ page }) => {
    await page.goto("/cdk/#" + id);
    await page.reload();
    await expect(page.getByRole("heading", { level: 1 })).toContainText(title);
  });
}
