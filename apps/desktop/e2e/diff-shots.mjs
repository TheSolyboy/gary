// Compare two folders of PNGs from shoot-themes.mjs pixel by pixel: for each picture, how many
// pixels differ at all, how many by more than 16 in a channel, and the largest difference.
// A picture of the differences (red on grey) is written to <diffdir> for each one that is not 0.
//
//   node e2e/diff-shots.mjs <before> <after> [diffdir]
import { chromium } from "@playwright/test";
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const [before, after, diffs] = process.argv.slice(2);
if (!before || !after) throw new Error("usage: node e2e/diff-shots.mjs <before> <after> [diffdir]");
if (diffs) mkdirSync(diffs, { recursive: true });

const browser = await chromium.launch();
const page = await browser.newPage();
const rows = [];
for (const name of readdirSync(before).filter((n) => n.endsWith(".png")).sort()) {
  if (!existsSync(join(after, name))) {
    rows.push([name, "missing", "", ""]);
    continue;
  }
  const [a, b] = [join(before, name), join(after, name)].map((p) => readFileSync(p).toString("base64"));
  const result = await page.evaluate(
    async ([x, y, wantPicture]) => {
      const load = async (b64) => {
        const bitmap = await createImageBitmap(await (await fetch(`data:image/png;base64,${b64}`)).blob());
        const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
        const ctx = canvas.getContext("2d");
        ctx.drawImage(bitmap, 0, 0);
        return { w: bitmap.width, h: bitmap.height, data: ctx.getImageData(0, 0, bitmap.width, bitmap.height).data };
      };
      const [p, q] = [await load(x), await load(y)];
      if (p.w !== q.w || p.h !== q.h) return { size: `${p.w}x${p.h} vs ${q.w}x${q.h}` };
      let any = 0;
      let big = 0;
      let most = 0;
      const out = new ImageData(p.w, p.h);
      for (let i = 0; i < p.data.length; i += 4) {
        const d = Math.max(
          Math.abs(p.data[i] - q.data[i]),
          Math.abs(p.data[i + 1] - q.data[i + 1]),
          Math.abs(p.data[i + 2] - q.data[i + 2]),
        );
        const grey = (p.data[i] + p.data[i + 1] + p.data[i + 2]) / 12;
        out.data.set(d ? [255, 40, 40, 255] : [grey, grey, grey, 255], i);
        if (d) any++;
        if (d > 16) big++;
        most = Math.max(most, d);
      }
      let picture = null;
      if (wantPicture && any) {
        const canvas = new OffscreenCanvas(p.w, p.h);
        canvas.getContext("2d").putImageData(out, 0, 0);
        const blob = await canvas.convertToBlob({ type: "image/png" });
        const bytes = new Uint8Array(await blob.arrayBuffer());
        let s = "";
        for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
        picture = btoa(s);
      }
      return { any, big, most, picture };
    },
    [a, b, Boolean(diffs)],
  );
  if (result.size) {
    rows.push([name, "size", result.size, ""]);
    continue;
  }
  if (result.picture) writeFileSync(join(diffs, name), Buffer.from(result.picture, "base64"));
  rows.push([name, result.any, result.big, result.most]);
}
await browser.close();

console.log("| picture | pixels that differ | by more than 16 | largest |");
console.log("|---|---:|---:|---:|");
for (const row of rows) console.log(`| ${row.join(" | ")} |`);
