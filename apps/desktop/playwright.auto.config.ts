import { defineConfig } from "@playwright/test";

// Auto in the web UI: the pickers, Settings > Auto, the switch and the slash commands, the
// hand-over line, "Ask the smart model instead", which model answered, and the usage split.
// Desktop and a 390 px phone with touch; see e2e/auto.spec.ts for the daemon and the fake model.
export default defineConfig({
  testDir: "e2e",
  testMatch: /auto\.spec\.ts/,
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
