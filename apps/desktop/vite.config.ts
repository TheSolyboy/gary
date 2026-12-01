/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

// `--mode web` builds the web UI (the same screens without chat) into the Python package, where
// gary serve hands it out under /. See src/lib/target.ts.
const WEB_OUT = fileURLToPath(new URL("../../gary/web/static", import.meta.url));

// Tauri expects a fixed port in dev and fails if it is taken.
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  clearScreen: false,
  server: { port: 1420, strictPort: true, host: "127.0.0.1" },
  preview: { port: 1420, strictPort: true, host: "127.0.0.1" },
  envPrefix: ["VITE_", "TAURI_ENV_"],
  build: {
    target: "es2022",
    sourcemap: false,
    chunkSizeWarningLimit: 1500,
    ...(mode === "web" ? { outDir: WEB_OUT, emptyOutDir: true } : {}),
  },
  test: {
    include: ["src/**/*.test.{ts,tsx}"],
    environment: "node",
  },
}));
