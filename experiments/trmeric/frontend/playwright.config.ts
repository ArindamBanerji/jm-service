import { defineConfig, devices } from "@playwright/test";

// Preview contains only the production assets. The suite deliberately starts no API server.
const port = Number(process.env.TRMERIC_TEST_PORT || 5178);
export default defineConfig({
  testDir: "./e2e",
  workers: 2,
  timeout: 45000,
  use: { baseURL: `http://localhost:${port}`, ...devices["Desktop Chrome"],
    viewport: { width: 1440, height: 1000 }, colorScheme: "light", reducedMotion: "reduce" },
  projects: [{ name: "trmeric" }],
  webServer: { command: `npx vite preview --host localhost --port ${port} --strictPort`, port,
    reuseExistingServer: false, timeout: 60000 },
});
