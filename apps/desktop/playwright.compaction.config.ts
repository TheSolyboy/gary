import { defineConfig } from "@playwright/test";

// Compaction in the web UI: the spinner that belongs to one chat, and the mark on the context
// meter. Desktop and a 390 px phone with touch; see e2e/compaction.spec.ts for the daemon and
// the fake model it needs.
export default defineConfig({
  testDir: "e2e",
  testMatch: /compaction\.spec\.ts/,
  timeout: 120_000,
  expect: { timeout: 15_000 },
  workers: 1,
  reporter: [["list"]],
  use: { colorScheme: "dark" },
  projects: [
    { name: "desktop", use: { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 } },
    {
      name: "phone",
      use: { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true },
    },
  ],
});
