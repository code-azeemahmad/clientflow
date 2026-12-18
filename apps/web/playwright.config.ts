import { defineConfig, devices } from "@playwright/test";

// E2E runs against the local stack (`make dev`) or CI's compose stack; browsers are installed in CI only.
export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 2 : 0,
  // Password hashing makes signup and sign-in take seconds on a dev stack.
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? [["github"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: process.env.PLAYWRIGHT_BASE_URL ?? "http://localhost:3000",
    trace: "on-first-retry",
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        launchOptions: {
          // For a browser inside the compose network, where the app's public names
          // (localhost:3000, storage.localhost) are other containers (docs/testing.md §6).
          args: process.env.E2E_HOST_RULES
            ? [`--host-resolver-rules=${process.env.E2E_HOST_RULES}`]
            : [],
        },
      },
    },
  ],
});
