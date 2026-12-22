/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig, type Plugin } from "vite";

// `--mode web` builds the web UI (the same screens without chat) into the Python package, where
// gary serve hands it out under /. See src/lib/target.ts.
const WEB_OUT = fileURLToPath(new URL("../../gary/web/static", import.meta.url));
// `--mode demo` builds the website's "Try Gary": the web UI with a made-up Gary in the page
// (src/demo), its data from demo/public, served from any folder.
const DEMO_OUT = fileURLToPath(new URL("./dist-demo", import.meta.url));
// The desktop app has a second page, the window of PC control (src/pc). The web builds do not.
const PAGES = ["index.html", "pc.html"].map((page) => fileURLToPath(new URL(page, import.meta.url)));

// The demo has its own public folder: it gets the theme's pre-paint script too (index.html).
const themeBoot = (): Plugin => ({
  name: "gary-theme-boot",
  apply: "build",
  generateBundle() {
    const source = readFileSync(fileURLToPath(new URL("./public/theme-boot.js", import.meta.url)), "utf8");
    this.emitFile({ type: "asset", fileName: "theme-boot.js", source });
  },
});

// Tauri expects a fixed port in dev and fails if it is taken.
export default defineConfig(({ mode }) => ({
  plugins: mode === "demo" ? [react(), themeBoot()] : [react()],
  ...(mode === "demo" ? { base: "./", publicDir: "demo/public" } : {}),
  clearScreen: false,
  server: { port: 1420, strictPort: true, host: "127.0.0.1" },
  preview: { port: 1420, strictPort: true, host: "127.0.0.1" },
  envPrefix: ["VITE_", "TAURI_ENV_"],
  build: {
    target: "es2022",
    sourcemap: false,
    chunkSizeWarningLimit: 1500,
    ...(mode === "web" || mode === "demo" ? {} : { rollupOptions: { input: PAGES } }),
    ...(mode === "web" ? { outDir: WEB_OUT, emptyOutDir: true } : {}),
    ...(mode === "demo" ? { outDir: DEMO_OUT, emptyOutDir: true } : {}),
  },
  test: {
    include: ["src/**/*.test.{ts,tsx}"],
    environment: "node",
  },
}));
