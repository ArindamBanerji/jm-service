import { test, expect } from "@playwright/test";
import { open, capture } from "./helpers";
test("test_five_questions_expandable", async ({ page }) => {
  await open(page, "evidence");
  const all = page.locator(".faq details");
  await expect(all).toHaveCount(5);
  for (let i = 0; i < 5; i++) {
    const item = all.nth(i);
    if (!(await item.evaluate((e) => (e as HTMLDetailsElement).open)))
      await item.locator("summary").click();
    await expect(item.locator(".answer-value")).toBeVisible();
    await item.locator("summary").click();
    await expect(item.locator(".answer-value")).toBeHidden();
  }
});
test("test_pricing_card_visible", async ({ page }) => {
  await open(page, "evidence");
  await expect(page.locator(".pricing")).toContainText(
    "$0.02 per scored decision"
  );
  await capture(page, "05-evidence-faq");
});
