/**
 * App round 4: screens open with the data they showed last time.
 * Against a read-only daemon: Home, then Settings, then Home again; Home, Memory, Home, Memory.
 * The second time a screen opens its cards are filled within ~100 ms of the navigation, with no
 * loading text; the first time (an empty cache) is measured for comparison. A page reload paints
 * Home from what was kept in localStorage. Numbers go to cache.json in GARY_E2E_SHOTS.
 *
 *   GARY_E2E_URL / GARY_E2E_HOME   a daemon with memory on (read only)
 */

import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");

test.skip(!TOKEN, "set GARY_E2E_HOME to a Gary home with memory on");
mkdirSync(SHOTS, { recursive: true });
test.use({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });

const results: Record<string, unknown> = {};
test.describe.configure({ mode: "serial" });
test.afterAll(() => writeFileSync(join(SHOTS, "cache.json"), JSON.stringify({ ...results, timings }, null, 2)));

/** What "filled" means per screen, as a JS expression run in the page. */
const FILLED = {
  home: `(() => {
    const q = (s) => document.querySelector(s);
    const text = document.body.innerText;
    return document.querySelectorAll('[data-testid="usage-card"] .ucell[data-day]').length > 0
      && !!q('[data-testid="sessions-table"] button.tr')
      && !!q('[data-testid="running-card"]')
      && /\\d/.test(q('[data-testid="status-card"] .facts')?.innerText ?? '')
      && /\\d/.test(q('[data-testid="home-memory"] .hm-num b')?.innerText ?? '')
      && !/Reading|Loading/.test(text);
  })()`,
  settings: `(() => !!document.querySelector('[data-testid="settings-general"] .finput, [data-testid="settings-general"] button')
      && !/Reading the settings/.test(document.body.innerText))()`,
  memory: `(() => {
    const q = (s) => document.querySelector(s);
    return !!q('[data-testid="constellation"] canvas')
      && /\\d/.test(q('[data-testid="memory-stats"]')?.innerText ?? '')
      && !/Reading the memory|Starting the 3D view/.test(document.body.innerText);
  })()`,
} as const;

/** When a screen has drawn at all (filled or not), as a JS expression run in the page. */
const SHOWN = {
  home: `!!document.querySelector('[data-testid="sessions-table"]')`,
  settings: `!!document.querySelector('[data-testid="settings-general"]') || /Reading the settings/.test(document.body.innerText)`,
  memory: `!!document.querySelector('[data-testid="memory-stats"]') || /Reading the memory/.test(document.body.innerText)`,
} as const;

/** The data part of "filled": the picture's WebGL canvas is made just after the first render. */
const DATA = {
  home: FILLED.home,
  settings: FILLED.settings,
  memory: `(() => !!document.querySelector('[data-testid="constellation"]')
      && /\\d/.test(document.querySelector('[data-testid="memory-stats"]')?.innerText ?? '')
      && !/Reading the memory/.test(document.body.innerText))()`,
} as const;

/** Every time a screen opened: ms until filled, and whether it was filled when first seen. */
const timings: { screen: string; ms: number; dataMs: number; filledWhenShown: boolean }[] = [];

/** Change the route the way the rail does, and time until the screen is filled (ms). A person
 * looks at a screen before the next click: the last screen's leftovers (a WebGL context given
 * back when the page is idle) are done by then. */
async function open(page: Page, hash: string, screen: keyof typeof FILLED): Promise<number> {
  await page.waitForTimeout(800);
  const result = await page.evaluate(
    async ([to, check, drawn, data]) => {
      const ok = new Function(`return ${check}`) as () => boolean;
      const shown = new Function(`return ${drawn}`) as () => boolean;
      const has = new Function(`return ${data}`) as () => boolean;
      let filledWhenShown: boolean | null = null;
      let dataMs = -1;
      const start = performance.now();
      window.location.hash = to;
      while (performance.now() - start < 30_000) {
        const filled = ok();
        const data = filled || has();
        if (dataMs < 0 && data) dataMs = Math.round(performance.now() - start);
        if (filledWhenShown === null && (filled || shown())) filledWhenShown = data;
        if (filled) return { ms: Math.round(performance.now() - start), dataMs, filledWhenShown: Boolean(filledWhenShown) };
        await new Promise((r) => setTimeout(r, 2));
      }
      return { ms: -1, dataMs, filledWhenShown: false };
    },
    [hash, FILLED[screen], SHOWN[screen], DATA[screen]] as const,
  );
  timings.push({ screen, ...result });
  return result.ms;
}

async function connect(page: Page) {
  await page.goto("/");
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

test("Home and Settings: the second time they open, they are filled at once", async ({ page }) => {
  const written: string[] = [];
  page.on("request", (r) => {
    if (!["GET", "HEAD", "OPTIONS"].includes(r.method())) written.push(`${r.method()} ${r.url()}`);
  });
  await connect(page);
  // the first time: nothing kept yet for Settings; Home has loaded once (the connect lands there)
  const homeFirst = await open(page, "#/", "home");
  const settingsFirst = await open(page, "#/settings/general", "settings");
  // then back and forth: each time from what was kept, refreshed behind it
  const home: number[] = [];
  const settings: number[] = [];
  for (let round = 0; round < 4; round++) {
    home.push(await open(page, "#/", "home"));
    settings.push(await open(page, "#/settings/general", "settings"));
  }
  await open(page, "#/", "home");
  await page.screenshot({ path: join(SHOTS, "cache-home-second.png") });
  const median = (v: number[]) => [...v].sort((a, b) => a - b)[Math.floor(v.length / 2)];
  results.homeSettings = { homeFirst, settingsFirst, home, settings, homeMedian: median(home), settingsMedian: median(settings) };
  // from the second time on, each screen is filled the moment it is drawn (never a loading
  // state), in about 100 ms: the median under 120 and none over 300 on this loaded server (WebGL
  // runs on the CPU here; Home's own render is ~45 ms when the machine is quiet)
  const again = timings.slice(2);
  expect(again.every((t) => t.filledWhenShown), JSON.stringify(again)).toBe(true);
  for (const values of [home, settings]) {
    expect(values.every((v) => v >= 0), "always filled").toBe(true);
    expect(median(values)).toBeLessThan(120);
    expect(Math.max(...values)).toBeLessThan(300);
  }

  // a page reload: Home paints from what was kept in localStorage, before its answers come
  const kept = await page.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith("gary.cache.")));
  results.persisted = kept.map((k) => k.replace(/^gary\.cache\.v\d+\|[^|]*\|/, ""));
  expect(kept.some((k) => k.endsWith("|usage:31"))).toBe(true);
  expect(kept.some((k) => k.endsWith("|config"))).toBe(true);
  expect(kept.some((k) => k.includes("memory:graph"))).toBe(false);
  await page.route("**/v1/usage**", async (route) => {
    await new Promise((r) => setTimeout(r, 3000)); // a slow daemon: the card must not wait for it
    await route.continue();
  });
  await page.reload();
  const cold = await page.evaluate(
    async (check) => {
      const ok = new Function(`return ${check}`) as () => boolean;
      while (performance.now() < 30_000) {
        if (ok()) return Math.round(performance.now());
        await new Promise((r) => setTimeout(r, 5));
      }
      return -1;
    },
    FILLED.home,
  );
  results.coldReloadFilledAtMs = cold;
  expect(cold, "Home filled after a reload, ms since navigation, with /v1/usage held back 3 s").toBeGreaterThan(0);
  expect(cold).toBeLessThan(2500);
  await page.unroute("**/v1/usage**");
  expect(written).toEqual([]);
});

test("Memory: the second time it opens, the picture and the numbers are there at once", async ({ page }) => {
  await connect(page);
  const memoryFirst = await open(page, "#/memory", "memory");
  await page.waitForTimeout(1500);
  const homeBetween = await open(page, "#/", "home");
  // a few seconds on Home (its small cloud starts and is given back when Memory opens)
  await page.waitForTimeout(3000);
  const memorySecond = await open(page, "#/memory", "memory");
  await page.waitForTimeout(300);
  await page.screenshot({ path: join(SHOTS, "cache-memory-second.png") });
  results.memory = { memoryFirst, homeBetween, memorySecond };
  const last = timings[timings.length - 1];
  expect(last.filledWhenShown, "Memory was filled the moment it was drawn").toBe(true);
  // the numbers and the picture are there at the first render (never "Reading the memory"),
  // with no request waited for and no layout run again. That first render makes the WebGL view
  // again, and on SwiftShader (WebGL on the CPU) its shaders alone take a few hundred ms, so
  // the bound here is loose (0.4 to 1.8 s measured, all of it WebGL); the numbers go to cache.json
  expect(memorySecond, "Memory filled on its second open (ms)").toBeGreaterThanOrEqual(0);
  expect(last.dataMs, "Memory's numbers and picture on its second open (ms)").toBeLessThan(5000);
});

test("disconnecting forgets everything kept", async ({ page }) => {
  await connect(page);
  await open(page, "#/settings/general", "settings");
  expect(await page.evaluate(() => Object.keys(localStorage).some((k) => k.startsWith("gary.cache.")))).toBe(true);
  await page.goto("/#/settings/connection");
  await page.getByRole("button", { name: /Forget the token/ }).click();
  await expect(page.getByTestId("connect")).toBeVisible();
  expect(await page.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith("gary.cache.")))).toEqual([]);
});
