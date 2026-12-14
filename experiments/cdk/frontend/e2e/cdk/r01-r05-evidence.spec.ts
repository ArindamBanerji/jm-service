import { expect, test } from "@playwright/test";

test("Fleet shows the three-seed transferred advantage at decision ten", async ({ page }) => {
  await page.goto("/cdk/#fleet");
  const panel = page.getByRole("region", { name: "Transfer intelligence evidence" });
  await expect(panel).toContainText("36.7 percentage points");
  await expect(panel).toContainText("3 paired seeds");
  await expect(page.getByRole("region", { name: "Two store simulation evidence" })).toContainText("Bayshore");
});

test("Fleet renders every transfer checkpoint from the published data", async ({ page }) => {
  await page.goto("/cdk/#fleet");
  const panel = page.getByRole("region", { name: "Transfer intelligence evidence" });
  for (const decision of ["0", "10", "50", "100", "200", "350"]) {
    await expect(panel.getByRole("columnheader", { name: decision, exact: true })).toBeVisible();
  }
});

test("Evidence shows the monthly net recovery trend", async ({ page }) => {
  await page.goto("/cdk/#evidence");
  const panel = page.getByRole("region", { name: "Capacity economics evidence" });
  await expect(panel).toContainText("$20,616.53");
  await expect(panel).toContainText("$23,690.42");
});

test("Evidence shows the holdout and scored no-show delta", async ({ page }) => {
  await page.goto("/cdk/#evidence");
  await expect(page.getByRole("region", { name: "Capacity economics evidence" })).toContainText("delta 0.54 percentage points");
  await expect(page.getByRole("region", { name: "Evidence reconciliation" })).toContainText("eight proof groups");
});

test("Recall Response shows the recall gate closing and reopening", async ({ page }) => {
  await page.goto("/cdk/#cdk-09");
  const recall = page.getByRole("region", { name: "Recall completion and drift evidence" });
  await expect(recall).toContainText("220");
  await expect(recall).toContainText("CLOSED");
  await expect(recall).toContainText("260");
  await expect(recall).toContainText("OPEN");
});

test("Recall Response reports completion rates and per-store gate status", async ({ page }) => {
  await page.goto("/cdk/#cdk-09");
  const recall = page.getByRole("region", { name: "Recall completion and drift evidence" });
  await expect(recall.getByRole("heading", { name: "Recall completion" })).toBeVisible();
  await expect(recall.getByText("Honda Dallas · OPEN")).toBeVisible();
  await expect(recall.getByText("Rural Chevy · CLOSED")).toBeVisible();
});
