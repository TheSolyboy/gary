/**
 * App round 4: the memory cloud floats instead of pulsing. Against
 * a read-only daemon, on the Memory page with the cloud's own turning stopped (an arrow key
 * turns it a step, and a hand on the picture stops the turning):
 *
 *   - Motion Full: the picture keeps changing (each memory and its links float), but the
 *     cloud's mean brightness stays flat over ~6 s: no heartbeat, no breathing.
 *   - Motion Reduced: nothing changes at all.
 *
 * Pixels, not flags: WebGL runs on the CPU here (SwiftShader, a few frames a second), so the
 * canvas is screenshotted every ~0.5 s and compared. Numbers go to drift.json in GARY_E2E_SHOTS.
 *
 *   GARY_E2E_URL / GARY_E2E_HOME   a daemon with memory on (read only)
 */

import { expect, test, type Locator, type Page } from "@playwright/test";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");

test.skip(!TOKEN, "set GARY_E2E_HOME to a Gary home with memory on");
mkdirSync(SHOTS, { recursive: true });

// small and at 1x: SwiftShader draws on the CPU, and a big 2x canvas takes seconds per screenshot
test.use({ viewport: { width: 1100, height: 720 }, deviceScaleFactor: 1 });

const results: Record<string, unknown> = {};
test.describe.configure({ mode: "serial" });
test.afterAll(() => writeFileSync(join(SHOTS, "drift.json"), JSON.stringify(results, null, 2)));

async function connect(page: Page) {
  await page.goto("/");
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

async function chooseMotion(page: Page, setting: "full" | "reduced") {
  await page.goto("/#/settings/appearance");
  const row = page.getByTestId("motion-setting");
  await row.locator(`button[data-value="${setting}"]`).click();
  await expect(row.locator(`button[data-value="${setting}"]`)).toHaveAttribute("aria-checked", "true");
}

/** Share of pixels that differ (any channel by more than 10) between two PNG screenshots. */
async function difference(page: Page, a: Buffer, b: Buffer): Promise<number> {
  return page.evaluate(
    async ([x, y]) => {
      const load = async (b64: string) => {
        const blob = await (await fetch(`data:image/png;base64,${b64}`)).blob();
        const bitmap = await createImageBitmap(blob);
        const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
        const ctx = canvas.getContext("2d")!;
        ctx.drawImage(bitmap, 0, 0);
        return ctx.getImageData(0, 0, bitmap.width, bitmap.height).data;
      };
      const [p, q] = [await load(x), await load(y)];
      let differ = 0;
      const n = Math.min(p.length, q.length) / 4;
      for (let i = 0; i < n; i++) {
        const o = i * 4;
        if (Math.abs(p[o] - q[o]) > 10 || Math.abs(p[o + 1] - q[o + 1]) > 10 || Math.abs(p[o + 2] - q[o + 2]) > 10)
          differ++;
      }
      return differ / n;
    },
    [a.toString("base64"), b.toString("base64")],
  );
}

interface Sample {
  clock: number;
  brightness: number;
}

/**
 * The cloud's mean brightness, read straight from WebGL, until its own clock has run `seconds`
 * (it runs slower than the wall clock when frames are slow) or `limit` seconds have passed.
 */
async function sampleBrightness(box: Locator, seconds: number, limit: number): Promise<Sample[]> {
  return box.evaluate(
    async (el, [want, cap]) => {
      const hooks = el as unknown as { garyBrightness(): number; garyClock(): number };
      const out: { clock: number; brightness: number }[] = [];
      const start = hooks.garyClock();
      const until = performance.now() + cap * 1000;
      while (performance.now() < until) {
        out.push({ clock: hooks.garyClock(), brightness: hooks.garyBrightness() });
        if (out[out.length - 1].clock - start >= want) break;
        await new Promise((r) => setTimeout(r, 120));
      }
      return out;
    },
    [seconds, limit] as const,
  );
}

type Points = { x: number; y: number }[];
const points = (box: Locator) => box.evaluate((el) => (el as unknown as { garyPoints(): Points }).garyPoints());

/** How far the memories moved on the screen between two readings, in CSS pixels. */
function moved(a: Points, b: Points) {
  const d = a
    .map((p, i) => (p.x < -999 || b[i].x < -999 ? null : Math.hypot(p.x - b[i].x, p.y - b[i].y)))
    .filter((v): v is number => v !== null)
    .sort((x, y) => x - y);
  return { median: d[Math.floor(d.length / 2)], max: d[d.length - 1], still: d.filter((v) => v < 0.05).length / d.length };
}

/** The Memory page's cloud with its own turning stopped, zoomed in a step. */
async function stillCamera(page: Page): Promise<Locator> {
  await page.goto("/#/memory");
  const box = page.locator('[data-testid="constellation"][data-view="3d"]');
  await expect(box.locator("canvas")).toBeVisible({ timeout: 90_000 });
  await page.waitForTimeout(3000); // the intro has played
  await box.focus();
  await page.keyboard.press("ArrowLeft"); // a hand on the picture: it stops turning by itself
  await page.keyboard.press("+");
  await page.waitForTimeout(1500); // the camera has arrived
  expect(await box.evaluate((el) => (el as unknown as { garyTurning(): boolean }).garyTurning())).toBe(false);
  return box;
}

const spread = (values: number[]) => {
  const mean = values.reduce((a, b) => a + b, 0) / values.length;
  return { mean, relative: (Math.max(...values) - Math.min(...values)) / mean };
};

test("Motion Full: memories float, the brightness stays flat", async ({ page }) => {
  await connect(page);
  await chooseMotion(page, "full");
  const box = await stillCamera(page);
  const canvas = box.locator("canvas");
  const firstShot = await canvas.screenshot({ animations: "allow" });
  const before = await points(box);
  const samples = await sampleBrightness(box, 6.5, 90);
  const after = await points(box);
  const lastShot = await canvas.screenshot({ animations: "allow" });
  const light = spread(samples.map((s) => s.brightness));
  const clock = samples[samples.length - 1].clock - samples[0].clock;
  const motion = moved(before, after);
  const changed = await difference(page, firstShot, lastShot);
  results.full = { samples: samples.length, clockSeconds: clock, brightness: samples, brightnessRange: light.relative, moved: motion, changed };
  writeFileSync(join(SHOTS, "drift-full-first.png"), firstShot);
  writeFileSync(join(SHOTS, "drift-full-last.png"), lastShot);
  expect(clock, "the cloud's clock ran 6 s").toBeGreaterThan(6);
  expect(samples.length).toBeGreaterThan(8);
  // every memory floats a little: most move, by a few pixels, none far
  expect(motion.still, "share of memories that did not move").toBeLessThan(0.05);
  expect(motion.median).toBeGreaterThan(0.3);
  expect(motion.max).toBeLessThan(40);
  expect(changed, "the picture changed").toBeGreaterThan(0.01);
  // and nothing pulses: the mean brightness varies by under 3 % over the 6 s
  expect(light.relative, "brightness is flat").toBeLessThan(0.03);
});

test("Motion Reduced: nothing moves", async ({ page }) => {
  await connect(page);
  await chooseMotion(page, "reduced");
  const box = await stillCamera(page);
  const canvas = box.locator("canvas");
  const firstShot = await canvas.screenshot({ animations: "allow" });
  const before = await points(box);
  await page.waitForTimeout(4000);
  const samples = await sampleBrightness(box, 1, 4);
  const after = await points(box);
  const lastShot = await canvas.screenshot({ animations: "allow" });
  const light = spread(samples.map((s) => s.brightness));
  const motion = moved(before, after);
  const changed = await difference(page, firstShot, lastShot);
  results.reduced = { samples: samples.length, clock: samples.map((s) => s.clock), brightnessRange: light.relative, moved: motion, changed };
  expect(motion.max, "no memory moved").toBeLessThan(0.01);
  expect(changed, "the cloud stands still").toBeLessThan(0.002);
  expect(light.relative).toBeLessThan(0.002);
  await chooseMotion(page, "full");
});
