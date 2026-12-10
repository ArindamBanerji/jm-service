import { expect, test } from "@playwright/test";
import replay from "../src/data/appointment_replay.json" with { type: "json" };

test("live selection sends only appointment data; verified response drives the UI", async ({
  page,
}) => {
  await page.goto("/cdk/#live");
  await page.getByRole("combobox", {name: "Dealer", exact: true}).selectOption("ford_midsize");
  await page.getByRole("combobox", {name: "Service type", exact: true}).selectOption("fleet");
  await page.getByRole("combobox", {name: "Source", exact: true}).selectOption("live");
  const slider = page.getByRole("slider", { name: "prior attendance" });
  await slider.focus();
  await slider.press("ArrowLeft");
  await expect(slider).toHaveValue("0.84");
  const preset = replay.cases.ford_midsize__fleet;
  await page.route("**/cdk/live/score", (route) => {
    const data = route.request().postDataJSON();
    expect(Object.keys(data).sort()).toEqual([
      "dealer",
      "factors",
      "request_id",
      "service",
    ]);
    expect(data.dealer).toBe("ford_midsize");
    expect(data.service).toBe("fleet");
    expect(data.factors.prior_attendance).toBe(0.84);
    expect(route.request().headers()).not.toHaveProperty("authorization");
    return route.fulfill({
      json: { ...preset.score, replay: false, elapsed_ms: 57 },
    });
  });
  await page.route("**/cdk/live/verify", (route) => {
    expect(route.request().postDataJSON()).toEqual({
      receipt_id: preset.score.receipt_id,
      outcome: "show",
    });
    return route.fulfill({
      json: { ...preset.show, replay: false, elapsed_ms: 69 },
    });
  });
  await page.getByRole("button", { name: "Score", exact: true }).click();
  await expect(page.locator("code")).toHaveText(preset.score.receipt_id);
  await page.getByRole("button", { name: "Customer showed up" }).click();
  await expect(page.locator(".live-output")).toContainText("CONFIRM");
  await expect(page.locator("meter")).toHaveCount(2);
  expect(await page.content()).not.toMatch(
    /Bearer\s+\S+|CDK_DEMO_API_KEY|PRIVATE KEY/
  );
});
test("endpoint outage switches to the selected rooftop's recorded outcome", async ({
  page,
}) => {
  await page.goto("/cdk/#live");
  await page.getByRole("combobox", {name: "Dealer", exact: true}).selectOption("rural_chevy");
  await page.getByRole("combobox", {name: "Source", exact: true}).selectOption("live");
  await page.route("**/cdk/live/score", (route) => route.abort());
  await page.getByRole("button", { name: "Score", exact: true }).click();
  await expect(page.getByText("REPLAY MODE", { exact: true })).toBeVisible();
  await expect(page.locator(".live-output").getByRole("status")).toContainText(
    "separate preset replay"
  );
  await page.getByRole("button", { name: "Customer no-showed" }).click();
  await expect(page.locator(".live-output")).toContainText(
    /NO_LABEL.*Learned false.*CLOSED/
  );
});
test("uncertain live verification retains its last completed step", async ({
  page,
}) => {
  await page.goto("/cdk/#live");
  await page.getByRole("combobox", {name: "Source", exact: true}).selectOption("live");
  await page.route("**/cdk/live/score", (route) =>
    route.fulfill({
      json: { ...replay.cases.honda_dallas__oil_change.score, replay: false },
    })
  );
  await page.route("**/cdk/live/verify", (route) =>
    route.fulfill({
      status: 503,
      json: {
        replay: true,
        last_step: "verified",
        verdict: "CONFIRM",
        learned: false,
      },
    })
  );
  await page.getByRole("button", { name: "Score", exact: true }).click();
  await page.getByRole("button", { name: "Customer showed up" }).click();
  await expect(page.locator(".live-output").getByRole("status")).toContainText(
    "Last live step: verified · CONFIRM · learned false"
  );
  await expect(page.getByText("REPLAY MODE", { exact: true })).toBeVisible();
});
