import { defineConfig } from "@playwright/test";

// Gary's own page and the "finished, not seen yet" marks in the web UI, against a real daemon and
// the fake model of the compaction test; see e2e/gary.spec.ts. Desktop at 1440 px and a 390 px
// phone with touch.
export default defineConfig({
  testDir: "e2e",
  testMatch: /gary\.spec\.ts/,
  timeout: 120_000,
  expect: { timeout: 20_000 },
  workers: 1,
  reporter: [["list"]],
  use: { colorScheme: "dark", actionTimeout: 15_000 },
  projects: [
    { name: "desktop", use: { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 } },
    {
      name: "phone",
      use: { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true },
    },
  ],
});
