import { defineConfig, devices } from "@playwright/test";

// The web UI as gary serve hands it out (npm run build:web, then restart the daemon): no Vite
// server, the page and the API come from the same origin. Desktop and phone sizes; see
// e2e/README.md.
export default defineConfig({
  testDir: "e2e",
  testMatch: /web\.spec\.ts/,
  timeout: 120_000,
  expect: { timeout: 20_000 },
  workers: 1,
  reporter: [["list"]],
  use: {
    colorScheme: "dark",
    // WebGL for the 3D memory view: headless Chromium draws it with SwiftShader, on the CPU
    launchOptions: { args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] },
  },
  projects: [
    {
      name: "desktop",
      use: { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 },
    },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
});
