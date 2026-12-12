import { test, expect } from "@playwright/test";

const screens = [
  ["cdk-06", "Fleet Overview"],
  ["cdk-08", "Store Diagnosis"],
  ["cdk-09", "Recall Response"],
  ["cdk-10", "CFO Holdout"],
  ["cdk-11", "Parts Acceptance"],
] as const;

for (const [hash, heading] of screens) {
  test(`${heading} renders in replay mode`, async ({ page }) => {
    const errors: string[] = [];
    page.on("console", (message) => { if (message.type() === "error") errors.push(message.text()); });
    await page.goto(`/cdk/#${hash}`);
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
    await expect(page.getByText("REPLAY MODE")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Proof behind the headline" })).toBeVisible();
    expect(errors).toEqual([]);
  });
}

test("navigates every fixed-operations screen and opens evidence", async ({ page }) => {
  await page.goto("/cdk/#cdk-06");
  for (const [hash, heading] of screens) {
    await page.goto(`/cdk/#${hash}`);
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
    await page.getByRole("button", { name: "Open drill-down" }).click();
    await expect(page.getByText("D01-D04 fixed-ops envelope")).toBeVisible();
    await expect(page.getByText(/1ed2b5359be6/)).toBeVisible();
  }
});

test("fixed-operations screens remain readable in dark mode", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/cdk/#cdk-09");
  await expect(page.getByRole("heading", { name: "Recall Response" })).toBeVisible();
  await expect(page.getByText("Gate timeline")).toBeVisible();
});

