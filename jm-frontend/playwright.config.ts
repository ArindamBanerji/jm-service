import { defineConfig } from '@playwright/test'

const origin = 'http://127.0.0.1:15180'
export default defineConfig({
  testDir: './tests',
  workers: 3,
  use: { baseURL: origin + '/jm/brain/', colorScheme: 'light', reducedMotion: 'reduce' },
  webServer: {
    command: 'npm run preview -- --host 127.0.0.1 --port 15180 --strictPort',
    url: origin + '/jm/brain/',
    reuseExistingServer: false,
  },
})
