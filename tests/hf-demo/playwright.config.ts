import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: '.', testMatch: '*.spec.ts', timeout: 30_000, retries: 1,
  expect: { timeout: 8_000 }, fullyParallel: true, workers: 4,
  use: { baseURL: process.env.HF_DEMO_ORIGIN || 'https://abanerji-rgi-demo.static.hf.space', browserName: 'chromium' },
  projects: [
    { name: 'desktop', use: { viewport: { width: 1440, height: 900 } } },
    { name: 'mobile', use: { viewport: { width: 375, height: 812 } } },
  ],
})
