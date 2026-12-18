import { defineConfig } from "@playwright/test";

/** Where the built UI is served; another port with GARY_E2E_APP (it must be in [serve] cors_origins). */
const APP = (process.env.GARY_E2E_APP ?? "http://127.0.0.1:1420").replace(/\/$/, "");

// End-to-end runs against a real gary serve; see e2e/README.md. The UI is served by
// `vite preview` on port 1420, one of the origins gary serve allows by default.
export default defineConfig({
  testDir: "e2e",
  testIgnore: /(web|compaction|fork)\.spec\.ts/, // the web UI, compaction and forks have their own configs
  timeout: 240_000,
  expect: { timeout: 20_000 },
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: APP,
    viewport: { width: 1240, height: 780 },
    deviceScaleFactor: 2,
    colorScheme: "dark",
    // WebGL for the 3D memory view: headless Chromium draws it with SwiftShader, on the CPU
    launchOptions: { args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] },
  },
  webServer: {
    command: "npm run preview",
    url: APP,
    reuseExistingServer: true,
    timeout: 60_000,
  },
});
