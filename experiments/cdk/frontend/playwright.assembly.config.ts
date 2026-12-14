import { defineConfig, devices } from "@playwright/test";

const port = Number(process.env.CDK_BROWSER_PORT || 4197);

export default defineConfig({
  testDir: "../../../tests/cdk",
  testMatch: "demo_assembly.spec.ts",
  workers: 1,
  use: {
    ...devices["Desktop Chrome"],
    baseURL: `http://localhost:${port}/cdk/`,
  },
  webServer: {
    command: `node node_modules/vite/bin/vite.js preview --configLoader native --host localhost --port ${port} --strictPort`,
    port,
    reuseExistingServer: process.env.CDK_REUSE_PREVIEW === "1",
  },
});
