import { test, expect } from "@playwright/test";
test("transfer chart, paired arms, per-seed checkpoints and caveat render", async ({
  page,
}) => {
  await page.goto("/cdk/#screen3");
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    "New Store Onboarding"
  );
  await expect
    .poll(() =>
      page
        .getByRole("img")
        .evaluate((el) => (el as HTMLImageElement).naturalWidth)
    )
    .toBeGreaterThan(0);
  const table = page.getByRole("table", {
    name: "Transfer and cold-start control",
  });
  for (const name of ["Transfer", "Cold start", "Mismatched"])
    await expect(table.getByRole("columnheader", { name })).toBeVisible();
  for (const seed of [21, 22, 23])
    await expect(
      page.getByRole("rowheader", { name: seed + " · Decisions to first OPEN" })
    ).toBeVisible();
  await expect(page.getByText("Inconclusive", { exact: true })).toBeVisible();
});
