import { expect, type Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
export async function open(page: Page, tab: string) {
  await page.goto("/trmeric/#" + tab);
  await expect(page.locator("header .mode")).toHaveText("REPLAY");
}
export async function capture(page: Page, name: string) {
  await page.evaluate(() => document.fonts.ready);
  await page.evaluate(() => window.scrollTo(0, 0));
  const folder = resolve("../screenshots");
  await mkdir(folder, { recursive: true });
  await page.screenshot({
    path: resolve(folder, name + ".png"),
    fullPage: true,
    animations: "disabled",
  });
}
