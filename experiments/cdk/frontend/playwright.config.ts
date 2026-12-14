import { defineConfig, devices } from "@playwright/test";

const port = Number(process.env.CDK_BROWSER_PORT || 4196);

export default defineConfig({
  testDir: "./e2e",
  workers: 2,
  use: { ...devices["Desktop Chrome"], baseURL: `http://localhost:${port}` },
  webServer: {
    command: `npm run preview -- --port ${port}`,
    port,
    reuseExistingServer: process.env.CDK_REUSE_PREVIEW === "1",
  },
});
