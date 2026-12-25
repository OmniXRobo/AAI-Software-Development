import { defineConfig, devices } from '@playwright/test'

// Runs against an application that is already started, with an empty database and the first account:
//   APP_URL (http://127.0.0.1:8000) and APP_ADMIN_PASSWORD. CHROMIUM names a browser that is installed already.
process.env.APP_MARK ??= Date.now().toString(36)

export default defineConfig({
  testDir: 'e2e',
  workers: 1,
  reporter: [['list'], ['json', { outputFile: 'test-results/report.json' }]],
  use: { baseURL: process.env.APP_URL ?? 'http://127.0.0.1:8000', trace: 'retain-on-failure', launchOptions: { executablePath: process.env.CHROMIUM || undefined } },
  projects: [{ name: 'chromium', use: devices['Desktop Chrome'] }],
})
