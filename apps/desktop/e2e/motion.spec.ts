/**
 * The Motion setting (Settings > Appearance) against the desk daemon: for Full, Follow system
 * and Reduced, with the system's reduced motion emulated and not, the memory cloud (on Memory
 * and on Home; skipped when the daemon's memory is off) and the live Quiff in the transcript,
 * idling and while a turn runs, either change from frame to frame over a few seconds or stand
 * still, as the setting says. Only reads until each case sends its one short turn; with a
 * scripted model (`[S:tool]`) the turns cost nothing.
 *
 * Pixels, not flags: the 3D canvas is compared as screenshots (WebGL on the CPU here, so a few
 * frames a second), Quiff as its own canvas sampled every 150 ms.
 *
 *   GARY_E2E_URL / GARY_E2E_HOME   the desk daemon
 *   GARY_E2E_SHOTS                 where the PNGs and motion.json go
 */

import { expect, test, type Locator, type Page } from "@playwright/test";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME
  ? readFileSync(join(HOME, "serve.token"), "utf8").trim()
  : (process.env.GARY_E2E_TOKEN ?? "");
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");

test.skip(!TOKEN, "set GARY_E2E_HOME (or GARY_E2E_TOKEN) to run against a real gary serve");
mkdirSync(SHOTS, { recursive: true });

type Setting = "full" | "system" | "reduced";
type Emulated = "no-preference" | "reduce";

const results: Record<string, unknown>[] = [];

async function connect(page: Page) {
  await page.goto("/");
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

/** Whether the daemon's memory is on: the clouds are only drawn then. */
async function memoryOn(page: Page): Promise<boolean> {
  return page.evaluate(
    async ([url, token]) => {
      const r = await fetch(`${url}/v1/status`, { headers: { Authorization: `Bearer ${token}` } });
      return Boolean((await r.json()).memory);
    },
    [URL, TOKEN],
  );
}

/** Pick the Motion setting the way a person does: Settings > Appearance. */
async function chooseMotion(page: Page, setting: Setting) {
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
        if (
          Math.abs(p[o] - q[o]) > 10 ||
          Math.abs(p[o + 1] - q[o + 1]) > 10 ||
          Math.abs(p[o + 2] - q[o + 2]) > 10
        ) {
          differ++;
        }
      }
      return differ / n;
    },
    [a.toString("base64"), b.toString("base64")],
  );
}

/** The largest change between the first screenshot and any later one over ~3 s. */
async function changeOver(page: Page, target: Locator, seconds = 3): Promise<number> {
  const first = await target.screenshot({ animations: "allow" });
  let most = 0;
  const end = Date.now() + seconds * 1000;
  while (Date.now() < end) {
    await page.waitForTimeout(600);
    const next = await target.screenshot({ animations: "allow" });
    most = Math.max(most, await difference(page, first, next));
  }
  return most;
}

/** How many different pictures Quiff's canvas showed, sampled every 150 ms. */
async function quiffFrames(quiff: Locator, seconds: number): Promise<number> {
  return quiff.evaluate(async (el, ms) => {
    const canvas = el as HTMLCanvasElement;
    const seen = new Set<string>();
    const end = performance.now() + ms;
    while (performance.now() < end) {
      seen.add(canvas.toDataURL());
      await new Promise((r) => setTimeout(r, 150));
    }
    return seen.size;
  }, seconds * 1000);
}

const CASES: { setting: Setting; emulated: Emulated; moving: boolean }[] = [
  { setting: "full", emulated: "no-preference", moving: true },
  { setting: "full", emulated: "reduce", moving: true },
  { setting: "system", emulated: "no-preference", moving: true },
  { setting: "system", emulated: "reduce", moving: false },
  { setting: "reduced", emulated: "no-preference", moving: false },
  { setting: "reduced", emulated: "reduce", moving: false },
];

// A cloud at rest changes a few percent of its pixels in 3 s (turning, breathing, the beat);
// a still one changes none. Quiff idles through 3 frames, then rests 2.6 s: 4.5 s sees them.
const MOVING = 0.01;
const STILL = 0.002;

test.describe.configure({ mode: "serial" });

test.afterAll(() => {
  writeFileSync(join(SHOTS, "motion.json"), JSON.stringify(results, null, 2));
});

test("Full is the default, and the Appearance section offers all three", async ({ page }) => {
  await connect(page);
  await page.goto("/#/settings/appearance");
  const row = page.getByTestId("motion-setting");
  await expect(row.locator('button[aria-checked="true"]')).toHaveAttribute("data-value", "full");
  await expect(row.getByRole("radio")).toHaveText(["Full", "Follow system", "Reduced"]);
  await page.getByTestId("settings-appearance").screenshot({ path: join(SHOTS, "motion-setting.png") });
});

for (const { setting, emulated, moving } of CASES) {
  test(`Motion ${setting}, system ${emulated}: ${moving ? "moves" : "still"}`, async ({ page }) => {
    const written: string[] = [];
    page.on("request", (r) => {
      if (!["GET", "HEAD", "OPTIONS"].includes(r.method())) written.push(`${r.method()} ${r.url()}`);
    });
    await page.emulateMedia({ reducedMotion: emulated });
    await connect(page);
    await chooseMotion(page, setting);
    expect(await page.evaluate(() => document.documentElement.dataset.motion)).toBe(
      moving ? "full" : "reduced",
    );

    let memory: number | null = null;
    let home: number | null = null;
    if (await memoryOn(page)) {
      // Memory: the 3D cloud at rest
      await page.goto("/#/memory");
      const cloud = page.locator('[data-view="3d"] canvas');
      await expect(cloud).toBeVisible();
      await page.waitForTimeout(2500); // the intro has played
      memory = await changeOver(page, cloud);
      await cloud.screenshot({ path: join(SHOTS, `motion-${setting}-${emulated}-memory.png`) });

      // Home: the small cloud in the Memory band
      await page.goto("/#/");
      const preview = page.getByTestId("memory-preview-3d");
      await preview.scrollIntoViewIfNeeded();
      await expect(preview.locator("canvas")).toBeVisible();
      await page.waitForTimeout(2500);
      home = await changeOver(page, preview.locator("canvas"));
    }

    // A session: the live Quiff under the newest answer, idling
    await page.goto("/#/chat");
    await page.locator(".spane .srow, [data-testid='session-row']").first().click();
    const live = page.getByTestId("turn-quiff");
    await expect(live).toHaveAttribute("data-place", "transcript");
    await expect(live).toHaveAttribute("data-state", "idle");
    await expect(live).toBeInViewport();
    const frames = await quiffFrames(live.locator("canvas"), 4.5);
    await page.getByTestId("live-quiff").screenshot({ path: join(SHOTS, `motion-${setting}-${emulated}-live.png`) });
    expect(written, "only reads so far").toEqual([]);

    // ...and while a turn runs: one state held (a command), sampled for 2 s
    await page.getByLabel("Message").fill("[S:tool] [N:6] Run one short command.");
    await page.getByTestId("send").click();
    await expect(live).toHaveAttribute("data-place", "transcript");
    await expect(live).toHaveAttribute("data-state", "command", { timeout: 15_000 });
    const working = await quiffFrames(live.locator("canvas"), 2);
    await page.getByTestId("live-quiff").screenshot({ path: join(SHOTS, `motion-${setting}-${emulated}-working.png`) });
    await expect(live).toHaveAttribute("data-running", "0", { timeout: 30_000 });

    results.push({ setting, emulated, moving, memory, home, quiffFrames: frames, workingFrames: working });
    if (moving) {
      if (memory !== null) expect(memory, "Memory's cloud changes").toBeGreaterThan(MOVING);
      if (home !== null) expect(home, "Home's cloud changes").toBeGreaterThan(MOVING);
      expect(frames, "Quiff shows more than one picture").toBeGreaterThan(1);
      expect(working, "Quiff works in more than one picture").toBeGreaterThan(1);
    } else {
      if (memory !== null) expect(memory, "Memory's cloud stands still").toBeLessThan(STILL);
      if (home !== null) expect(home, "Home's cloud stands still").toBeLessThan(STILL);
      expect(frames, "Quiff shows one picture").toBe(1);
      expect(working, "Quiff works in one picture").toBe(1);
    }
  });
}

test("in a turn, the live Quiff works under the answer, then is done, then idles again", async ({ page }) => {
  await connect(page);
  await page.goto("/#/chat");
  await page.getByTestId("new-chat").click();
  const dock = page.getByTestId("turn-quiff");
  await expect(dock).toHaveAttribute("data-state", "idle");
  // every state the dock shows, recorded in the page as it changes
  await page.evaluate(() => {
    // the whole page, not one element: the composer may be drawn again when the chat gets its id
    const seen = ((window as unknown as { quiffStates: string[] }).quiffStates = ["idle"]);
    new MutationObserver(() => {
      // the live Quiff, not the jump that carries it into the transcript
      const state = document.querySelector<HTMLElement>('[data-testid="turn-quiff"]:not([data-flying])')?.dataset.state;
      if (state && seen[seen.length - 1] !== state) seen.push(state);
    }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-state"] });
  });
  await page.getByLabel("Message").fill(
    "[S:tool] [N:2] Run the shell command `echo quiff-dock` with your terminal tool, then answer with one word.",
  );
  await page.getByTestId("send").click();
  await expect(dock).toHaveAttribute("data-running", "1");
  await expect(dock).toHaveAttribute("data-place", "transcript");
  await expect(dock).toBeInViewport();
  await page.getByTestId("live-quiff").screenshot({ path: join(SHOTS, "motion-turn-live.png") });
  await expect(dock).toHaveAttribute("data-running", "0", { timeout: 120_000 });
  await expect(dock).toHaveAttribute("data-state", "idle", { timeout: 10_000 });
  const seen = new Set(await page.evaluate(() => (window as unknown as { quiffStates: string[] }).quiffStates));
  const working = [...seen].filter((s) => !["idle", "done", "error"].includes(s));
  results.push({ turn: [...seen] });
  expect(working.length, `states seen: ${[...seen].join(", ")}`).toBeGreaterThan(0);
  // a tool call shows as its own state (the model decides whether it calls one)
  if ((await page.locator(".tools").count()) > 0) {
    expect([...seen].some((s) => ["command", "working", "reading"].includes(s)), [...seen].join(", ")).toBe(true);
  }
});
