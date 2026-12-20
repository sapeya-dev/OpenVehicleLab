import { defineConfig, devices } from "@playwright/test";

// Runs the real backend (`toyotascan serve`) with a fresh temporary sessions
// folder and drives the built dashboard it serves. Build first: npm run build.
const PORT = Number(process.env.TOYOTASCAN_E2E_PORT ?? 8799);

export default defineConfig({
  testDir: "e2e",
  // The comprehension screenshots (rubric U1) are captured on demand: npm run rubric:shots
  testIgnore: process.env.RUBRIC_SHOTS ? [] : ["**/shots.spec.ts"],
  workers: 1,               // the backend runs one session at a time
  fullyParallel: false,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  outputDir: "test-results",
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    ...devices["Desktop Chrome"],
    acceptDownloads: true,
    trace: "retain-on-failure",
  },
  webServer: {
    command: `sh -c 'D=$(mktemp -d); exec ../../.venv/bin/toyotascan serve --port ${PORT} --sessions "$D"'`,
    url: `http://127.0.0.1:${PORT}/`,
    reuseExistingServer: false,
    timeout: 30_000,
  },
});
