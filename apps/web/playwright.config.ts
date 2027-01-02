import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

const ci = Boolean(process.env.CI);

// Needs local Supabase. Uses the API and web app that are already running, or starts them.
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: ci,
  retries: 0,
  workers: 2,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: ci ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    ...devices["Desktop Chrome"],
    // Not 127.0.0.1: Next.js writes redirects to a loopback address as localhost.
    baseURL: "http://localhost:3000",
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: "uv run python -m app",
      cwd: path.resolve(__dirname, "../api"),
      env: { FAKE_PROVIDERS: "true" },
      url: "http://127.0.0.1:8000/api/v1/health",
      reuseExistingServer: !ci,
      timeout: 60_000,
    },
    {
      command: "pnpm start",
      url: "http://localhost:3000/sign-in",
      reuseExistingServer: !ci,
      timeout: 60_000,
    },
  ],
});
