// The README's drawn pictures: docs/readme/src/<name>.html to docs/readme/<name>.webp. The banner,
// the hold-to-approve card and the section divider are short loops: each page draws itself at loop
// position u (window.draw(u), from src/pixel.js), and Pillow joins the frames into an animated WebP.
// Usage: node e2e/shoot-readme-art.mjs [banner|hero|approve|divider ...]
import { chromium } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const docs = resolve(here, "../../../docs/readme");
// name: [width, height, selector, frames, ms per frame]
const pictures = {
  banner: [1280, 440, "#banner", 36, 100],
  hero: [1900, 780, "#hero", 1, 0],
  approve: [1280, 480, "#approve", 60, 80],
  divider: [1280, 48, "#divider", 30, 90],
};
const wanted = process.argv.slice(2).length ? process.argv.slice(2) : Object.keys(pictures);
const browser = await chromium.launch();
for (const name of wanted) {
  const [width, height, selector, frames, ms] = pictures[name];
  const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 2 });
  await page.goto(`file://${docs}/src/${name}.html`);
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(400);
  const dir = mkdtempSync(join(tmpdir(), `readme-${name}-`));
  const shots = [];
  for (let i = 0; i < frames; i++) {
    await page.evaluate((u) => window.draw && window.draw(u), i / frames);
    const png = join(dir, `${String(i).padStart(3, "0")}.png`);
    await page.locator(selector).screenshot({ path: png, omitBackground: true });
    shots.push(png);
  }
  execFileSync("uv", ["run", "--with", "pillow", "python", "-c", `
import json, sys
from PIL import Image
shots, out, ms = json.loads(sys.argv[1]), sys.argv[2], int(sys.argv[3])
ims = [Image.open(p).convert("RGBA") for p in shots]
if len(ims) == 1:
    ims[0].save(out, "WEBP", quality=88, method=6)
else:
    ims[0].save(out, "WEBP", save_all=True, append_images=ims[1:], duration=ms, loop=0, quality=82, method=6)
`, JSON.stringify(shots), `${docs}/${name}.webp`, String(ms)]);
  rmSync(dir, { recursive: true });
  console.log(`wrote docs/readme/${name}.webp (${frames} frame${frames > 1 ? "s" : ""})`);
}
await browser.close();
