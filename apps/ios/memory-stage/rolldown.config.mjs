// Bundles page.ts (the desktop's Stage and its graph code) into one script for memory-stage.html.
// Run through apps/ios/scripts/memory_stage.py, which inlines the script into page.html and
// records every source file the bundle was made from (MEMORY_STAGE_MODULES).
import { writeFileSync } from "node:fs";

export default {
  input: new URL("./page.ts", import.meta.url).pathname,
  platform: "browser",
  // target.ts reads import.meta.env.MODE (Vite fills it in); without these the bundle throws
  transform: {
    define: {
      "import.meta.env": JSON.stringify({ MODE: "ios", DEV: false, PROD: true }),
      "import.meta.env.MODE": JSON.stringify("ios"),
      "import.meta.env.DEV": "false",
      "import.meta.env.PROD": "true",
      "process.env.NODE_ENV": JSON.stringify("production"),
    },
  },
  plugins: [
    {
      name: "gary-modules",
      generateBundle() {
        // every module rolldown loaded, also ones tree-shaken away, so any change counts
        const ids = new Set(this.getModuleIds());
        writeFileSync(process.env.MEMORY_STAGE_MODULES, JSON.stringify([...ids].sort(), null, 1));
      },
    },
  ],
  output: {
    file: process.env.MEMORY_STAGE_OUT,
    format: "iife",
    minify: true,
    codeSplitting: false,
    comments: { legal: false },
  },
};
