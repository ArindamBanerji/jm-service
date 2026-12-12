import { test, expect } from "@playwright/test";
import { open, capture } from "./helpers";
test("test_dependency_graph_renders", async ({ page }) => {
  await open(page, "propagation");
  await expect(page.locator("svg [data-node]")).toHaveCount(15);
  await expect(page.locator("svg .edge")).toHaveCount(8);
  await expect(page.getByText("Simulated — JM v3 Roadmap")).toBeVisible();
});
test("test_stall_button_changes_downstream", async ({ page }) => {
  await open(page, "propagation");
  await page.getByRole("button", { name: "Stall SAP Migration" }).click();
  await expect(page.locator(".graph-node.changed")).toHaveCount(3);
  await expect(page.locator("tbody .changed-text")).toHaveCount(3);
  await expect(page.locator(".gate-transition")).toContainText("CLOSED");
  await capture(page, "04-propagation");
});
