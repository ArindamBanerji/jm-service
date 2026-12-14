import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "../../../tests/cdk",
  testMatch: "demo_assembly.spec.ts",
  workers: 1,
  use: {
    ...devices["Desktop Chrome"],
    baseURL: "http://127.0.0.1:4173/cdk/",
  },
  webServer: {
    command: "npm run preview -- --host 127.0.0.1",
    port: 4173,
    reuseExistingServer: false,
  },
});
