import { defineConfig } from "@playwright/test";

// End-to-end runs against a real gary serve; see e2e/README.md. The UI is served by
// `vite preview` on port 1420, one of the origins gary serve allows by default.
export default defineConfig({
  testDir: "e2e",
  testIgnore: /web\.spec\.ts/, // the web UI has its own config: playwright.web.config.ts
  timeout: 240_000,
  expect: { timeout: 20_000 },
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: "http://127.0.0.1:1420",
    viewport: { width: 1240, height: 780 },
    deviceScaleFactor: 2,
    colorScheme: "dark",
    // WebGL for the 3D memory view: headless Chromium draws it with SwiftShader, on the CPU
    launchOptions: { args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] },
  },
  webServer: {
    command: "npm run preview",
    url: "http://127.0.0.1:1420",
    reuseExistingServer: true,
    timeout: 60_000,
  },
});
