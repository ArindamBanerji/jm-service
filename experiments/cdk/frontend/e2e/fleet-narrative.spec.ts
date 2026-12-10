import { expect, test } from "@playwright/test";
test("each store connects a pilot question to local evidence and modeled dollars", async ({
  page,
}) => {
  await page.goto("/cdk/#fleet");
  const cards = page.getByRole("article");
  for (const [i, story] of [
    "morning fleet",
    "Saturday appointment",
    "service director",
    "repair-order",
    "Four source rooftops",
  ].entries()) {
    const card = cards.nth(i);
    await expect(card.locator(".story")).toContainText(story);
    await expect(card.locator(".factor")).toContainText(
      /Top discriminating factor.*0\.\d/
    );
    await expect(card.locator(".impact").last()).toContainText(
      /Modeled.*\$48K.*\$20K/
    );
  }
});
