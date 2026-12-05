import { defineConfig, devices } from "@playwright/test";

// E2E runs against the PRODUCTION build (the service worker is disabled in dev).
// Build first: `npm run build`. The backend must be running (Backend: docker compose --profile dev up -d api).
const PORT = Number(process.env.E2E_PORT ?? 3100);
const BACKEND_ORIGIN = process.env.BACKEND_ORIGIN ?? "http://127.0.0.1:8001";

export default defineConfig({
  testDir: "tests/e2e",
  fullyParallel: false,
  workers: 1,
  timeout: 90_000,
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: "retain-on-failure",
    serviceWorkers: "allow",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `npx next start -p ${PORT} -H 127.0.0.1`,
    url: `http://127.0.0.1:${PORT}/`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
    env: { BACKEND_ORIGIN, NODE_ENV: "production" },
  },
});
