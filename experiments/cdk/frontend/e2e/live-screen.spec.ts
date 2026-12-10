import { expect, test } from "@playwright/test";
import replay from "../src/data/appointment_replay.json" with { type: "json" };

test("live selection sends only appointment data; verified response drives the UI", async ({
  page,
}) => {
  await page.goto("/cdk/#live");
  await page.getByRole("combobox", {name: "Dealer", exact: true}).selectOption("ford_midsize");
  await page.getByRole("combobox", {name: "Service type", exact: true}).selectOption("transmission_service");
  await page.getByRole("combobox", {name: "Source", exact: true}).selectOption("live");
  for (const name of Object.keys(replay.factors)) {
    await expect(page.getByRole("slider", {name: name.replaceAll("_", " "), exact:true})).toBeVisible();
  }
  const timeline = page.getByRole("region", {name:"Production Verification Flow"});
  await expect(timeline).toContainText("RO #4471");
  await expect(timeline).toContainText("VERIFIED NO-SHOW");
  await expect(page.getByRole("combobox", {name:"Service type", exact:true}).locator("option")).toHaveCount(7);
  const slider = page.getByRole("slider", { name: "prior show rate" });
  await slider.focus();
  await slider.press("ArrowLeft");
  await expect(slider).toHaveValue("0.84");
  const preset = replay.cases.ford_midsize__transmission_service;
  await page.route("**/cdk/live/score", (route) => {
    const data = route.request().postDataJSON();
    expect(Object.keys(data).sort()).toEqual([
      "dealer",
      "factors",
      "request_id",
      "service",
    ]);
    expect(data.dealer).toBe("ford_midsize");
    expect(data.service).toBe("transmission_service");
    expect(Object.keys(data.factors).sort()).toEqual(Object.keys(replay.factors).sort());
    expect(data.factors.repair_order_type).toBe(replay.services.transmission_service);
    expect(data.factors.prior_show_rate).toBe(0.84);
    expect(route.request().headers()).not.toHaveProperty("authorization");
    return route.fulfill({
      json: { ...preset.score, category: "ford_midsize__diagnostic", replay: false, elapsed_ms: 57 },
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
  await expect(page.locator(".live-output")).toContainText(/Existing JM service bucket · diagnostic/);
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
      json: { ...replay.cases.honda_dallas__express_maintenance.score, replay: false },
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
