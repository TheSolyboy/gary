// The README's drawn pictures: docs/readme/src/<name>.html to docs/readme/<name>.webp, for the
// banner and the hero (desktop, terminal and iPhone together).
// Usage: node e2e/shoot-readme-art.mjs [banner|hero ...]   (Chromium writes a PNG; Pillow the WebP)
import { chromium } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { rmSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const docs = resolve(here, "../../../docs/readme");
const pictures = { banner: [1280, 440, "#banner"], hero: [1900, 780, "#hero"] };
const wanted = process.argv.slice(2).length ? process.argv.slice(2) : Object.keys(pictures);
const browser = await chromium.launch();
for (const name of wanted) {
  const [width, height, selector] = pictures[name];
  const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 2 });
  await page.goto(`file://${docs}/src/${name}.html`);
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(500);
  const png = `${docs}/src/.${name}.png`;
  await page.locator(selector).screenshot({ path: png, omitBackground: true });
  execFileSync("uv", ["run", "python", "-c",
    `from PIL import Image; Image.open(${JSON.stringify(png)}).save(${JSON.stringify(`${docs}/${name}.webp`)}, "WEBP", quality=88, method=6)`]);
  rmSync(png);
  console.log(`wrote docs/readme/${name}.webp`);
}
await browser.close();
