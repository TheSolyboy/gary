import { defineConfig } from "@playwright/test";

const PORT = Number(process.env.GARY_MEMORY_PORT ?? 8817);

// The Memory page's picture, tried in the browser-only demo (made-up data, no daemon):
//   npm run build:demo && npm run e2e:memory
export default defineConfig({
  testDir: "e2e",
  testMatch: /memory-close\.spec\.ts/,
  timeout: 240_000,
  expect: { timeout: 20_000 },
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    viewport: { width: 1240, height: 780 },
    colorScheme: "dark",
    launchOptions: { args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] },
  },
  webServer: {
    command: `npx vite preview --mode demo --outDir dist-demo --port ${PORT} --strictPort`,
    url: `http://127.0.0.1:${PORT}`,
    reuseExistingServer: false,
    timeout: 60_000,
  },
});
