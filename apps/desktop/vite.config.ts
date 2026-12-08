/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

// `--mode web` builds the web UI (the same screens without chat) into the Python package, where
// gary serve hands it out under /. See src/lib/target.ts.
const WEB_OUT = fileURLToPath(new URL("../../gary/web/static", import.meta.url));
// `--mode demo` builds the website's "Try Gary": the web UI with a made-up Gary in the page
// (src/demo), its data from demo/public, served from any folder.
const DEMO_OUT = fileURLToPath(new URL("./dist-demo", import.meta.url));

// Tauri expects a fixed port in dev and fails if it is taken.
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  ...(mode === "demo" ? { base: "./", publicDir: "demo/public" } : {}),
  clearScreen: false,
  server: { port: 1420, strictPort: true, host: "127.0.0.1" },
  preview: { port: 1420, strictPort: true, host: "127.0.0.1" },
  envPrefix: ["VITE_", "TAURI_ENV_"],
  build: {
    target: "es2022",
    sourcemap: false,
    chunkSizeWarningLimit: 1500,
    ...(mode === "web" ? { outDir: WEB_OUT, emptyOutDir: true } : {}),
    ...(mode === "demo" ? { outDir: DEMO_OUT, emptyOutDir: true } : {}),
  },
  test: {
    include: ["src/**/*.test.{ts,tsx}"],
    environment: "node",
  },
}));
