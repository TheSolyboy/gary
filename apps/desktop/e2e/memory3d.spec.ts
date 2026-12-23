/**
 * The Memory screen's 3D view against the desk daemon (read only), in the desktop app's UI:
 * idle, turned, zoomed, a memory selected with the camera flying to it, search, filters, the
 * keyboard, the reset button, the flat-map toggle, reduced motion, pausing when the page is
 * hidden, the fallback without WebGL, how fast it draws with 500 and 2000 memories (a made-up
 * graph served in place of the daemon's), and a short video of it turning and breathing.
 *
 *   GARY_E2E_URL / GARY_E2E_HOME   the desk daemon (its memory is only read)
 *   GARY_E2E_SHOTS                 where the PNGs, the fps numbers and the video go
 *
 * Headless Chromium draws WebGL with SwiftShader on the CPU, so the fps numbers here say how
 * the view scales, not what a GPU does.
 */

import { expect, test, type Page } from "@playwright/test";
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { compactNumber } from "../src/lib/strings";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME
  ? readFileSync(join(HOME, "serve.token"), "utf8").trim()
  : (process.env.GARY_E2E_TOKEN ?? "");
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");

test.skip(!TOKEN, "set GARY_E2E_HOME (or GARY_E2E_TOKEN) to run against a real gary serve");
mkdirSync(SHOTS, { recursive: true });

type Pt = { x: number; y: number; links: number; index: number };

async function shot(page: Page, name: string) {
  await page.waitForTimeout(400);
  await page.screenshot({ path: join(SHOTS, `${name}.png`) });
}

async function connect(page: Page, sharp = true) {
  // Screenshots keep the full resolution; on SwiftShader the view would otherwise lower it
  // to keep its frame rate up, as it does on a slow machine.
  if (sharp) await page.addInitScript(() => localStorage.setItem("gary.memory3d.sharp", "1"));
  await page.goto("/");
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

/** Fail the test on any request that would change the memory. */
function readOnly(page: Page): string[] {
  const writes: string[] = [];
  page.on("request", (request) => {
    if (["PATCH", "DELETE", "PUT", "POST"].includes(request.method()) && request.url().includes("/v1/memory")) {
      writes.push(`${request.method()} ${request.url()}`);
    }
  });
  return writes;
}

async function openMemory(page: Page) {
  await page.locator(".rail").getByRole("button", { name: "Memory", exact: true }).click();
  await expect(page.locator('[data-view="3d"] canvas')).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(2400); // it unfolds from the middle
}

async function points(page: Page): Promise<Pt[]> {
  const stage = page.getByTestId("constellation");
  const box = (await stage.boundingBox())!;
  const list = await stage.evaluate((el) =>
    (el as unknown as { garyPoints: () => { x: number; y: number; links: number }[] }).garyPoints(),
  );
  return list
    .map((p, index) => ({ ...p, index, x: box.x + p.x, y: box.y + p.y }))
    .filter((p) => p.x > box.x + 40 && p.x < box.x + box.width - 40)
    .filter((p) => p.y > box.y + 50 && p.y < box.y + box.height - 60);
}

const stageCall = (page: Page, name: "garyFps" | "garyRunning" | "garyTurning" | "garySelected") =>
  page
    .getByTestId("constellation")
    .evaluate((el, fn) => (el as unknown as Record<string, () => number | boolean>)[fn](), name);

/** How far the points moved once each frame is centred and scaled to the same spread. */
function shapeDrift(a: Pt[], b: Pt[]): number {
  const pairs = a.flatMap((p) => {
    const q = b.find((other) => other.index === p.index);
    return q ? [[p, q] as const] : [];
  });
  const norm = (pts: readonly { x: number; y: number }[]) => {
    const cx = pts.reduce((s, p) => s + p.x, 0) / pts.length;
    const cy = pts.reduce((s, p) => s + p.y, 0) / pts.length;
    const r = Math.sqrt(pts.reduce((s, p) => s + (p.x - cx) ** 2 + (p.y - cy) ** 2, 0) / pts.length) || 1;
    return pts.map((p) => ({ x: (p.x - cx) / r, y: (p.y - cy) / r }));
  };
  const na = norm(pairs.map(([p]) => p));
  const nb = norm(pairs.map(([, q]) => q));
  return Math.max(0, ...na.map((p, i) => Math.hypot(nb[i].x - p.x, nb[i].y - p.y)));
}

/** How much farther from (cx, cy) the same memories are in `b` than in `a` (the median). */
function growth(a: Pt[], b: Pt[], cx: number, cy: number): number {
  const ratios: number[] = [];
  for (const p of a) {
    const q = b.find((other) => other.index === p.index);
    const from = Math.hypot(p.x - cx, p.y - cy);
    if (q && from > 20) ratios.push(Math.hypot(q.x - cx, q.y - cy) / from);
  }
  ratios.sort((x, y) => x - y);
  return ratios[Math.floor(ratios.length / 2)] ?? 0;
}

test("3D memory: idle, turned, zoomed, selected, search and filter (read only)", async ({
  page,
}) => {
  const stats = (
    await (await fetch(`${URL}/v1/memory/stats`, { headers: { Authorization: `Bearer ${TOKEN}` } })).json()
  ) as { total: number; kinds: Record<string, number> };
  test.skip(!stats?.total, "the desk daemon's memory is empty or off");
  const writes = readOnly(page);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));

  await connect(page);
  await openMemory(page);
  // every memory of the bank (API 13), not the newest N
  await expect(page.getByTestId("memory-legend")).toContainText(`${compactNumber(stats.total)} memories`);
  await expect(page.getByTestId("memory-legend")).not.toContainText(" of ");
  await expect(page.getByTestId("memory-flat-note")).toHaveCount(0);
  await shot(page, "30-memory-3d-idle");

  // it turns by itself while idle
  const a = await points(page);
  await page.waitForTimeout(2500);
  const b = await points(page);
  const moved = a.filter((p) => {
    const q = b.find((other) => other.index === p.index);
    return q && Math.hypot(q.x - p.x, q.y - p.y) > 3;
  });
  expect(moved.length).toBeGreaterThan(a.length / 5);

  // dragging turns it, and stops the turning on its own
  const box = (await page.getByTestId("constellation").boundingBox())!;
  const cx = box.x + box.width / 2;
  const cy = box.y + box.height / 2;
  await page.mouse.move(cx, cy);
  await page.mouse.down();
  for (let i = 1; i <= 14; i++) await page.mouse.move(cx + i * 20, cy - i * 6);
  await page.mouse.up();
  await page.waitForTimeout(1600);
  await shot(page, "31-memory-3d-turned");
  const still1 = await points(page);
  await page.waitForTimeout(800);
  const still2 = await points(page);
  // it no longer turns by itself (the heartbeat still swells it a little, so the points are not
  // pixel-still: compare the shape, which turning would change by far more)
  expect(await stageCall(page, "garyTurning")).toBe(false);
  expect(shapeDrift(still1, still2)).toBeLessThan(0.06);

  // the wheel zooms in: the same memories move away from the middle
  const before = await points(page);
  await page.mouse.move(cx, cy);
  for (let i = 0; i < 4; i++) {
    await page.mouse.wheel(0, -100);
    await page.waitForTimeout(150);
  }
  await page.waitForTimeout(1200);
  expect(growth(before, await points(page), cx, cy)).toBeGreaterThan(1.12);
  await shot(page, "32-memory-3d-zoomed");
  await page.getByRole("button", { name: "Reset view" }).click();
  await page.waitForTimeout(1600);

  // hover: tooltip; click: detail opens and the camera flies to the memory
  const all = await points(page);
  const hub = all.reduce((x, y) => (y.links > x.links ? y : x));
  await page.mouse.move(hub.x, hub.y);
  const tip = page.getByTestId("memory-tooltip");
  await expect(tip).toHaveCSS("opacity", "1");
  await expect(tip).toContainText("click to open");
  await shot(page, "33-memory-3d-hover");
  await page.mouse.click(hub.x, hub.y);
  const detail = page.getByTestId("memory-detail");
  await expect(detail).toBeVisible();
  await expect(page.getByTestId("memory-links")).toContainText(/semantic|temporal|entity|causal/i);
  await page.mouse.move(box.x + box.width - 10, box.y + box.height - 10);
  // after the flight the memory sits in the middle of the picture. With the whole bank in tight
  // lumps the pointer can pick a neighbour in front of the hub, so follow the one picked; and
  // poll, since SwiftShader draws a frame every few hundred ms and the 1 s flight lands late.
  const picked = Number(await stageCall(page, "garySelected"));
  expect(picked).toBeGreaterThanOrEqual(0);
  const offCentre = async () => {
    const at = await page.getByTestId("constellation").evaluate(
      (el, index) =>
        (el as unknown as { garyPoints: () => { x: number; y: number }[] }).garyPoints()[index],
      picked,
    );
    return Math.max(Math.abs(at.x - box.width / 2) / box.width, Math.abs(at.y - box.height / 2) / box.height);
  };
  await expect.poll(offCentre, { timeout: 6000, intervals: [300] }).toBeLessThan(0.14); // it leans towards its neighbours
  await shot(page, "34-memory-3d-selected");

  // a link in the panel opens that memory, and Escape closes it
  const text = await page.getByTestId("memory-text").innerText();
  await page.getByTestId("memory-links").locator(".lrow").first().click();
  await expect(page.getByTestId("memory-text")).not.toHaveText(text);
  await page.getByTestId("constellation").focus();
  await page.keyboard.press("Escape");
  await expect(detail).toHaveCount(0);

  // search lights up matches across the bank and dims the rest
  const word = process.env.GARY_E2E_MEMORY_WORD ?? "Benny";
  await page.getByLabel("Search memories").fill(word);
  const matches = page.getByTestId("memory-matches");
  await expect(matches.locator(".mrow").first()).toBeVisible();
  await expect(page.getByTestId("memory-legend")).toContainText("match");
  await page.getByRole("button", { name: "Reset view" }).click();
  await page.waitForTimeout(1500);
  await shot(page, "35-memory-3d-search");
  await matches.locator(".mrow").first().click();
  await expect(detail).toContainText(new RegExp(word, "i"));
  await page.getByTestId("back-to-matches").click();
  await page.getByLabel("Search memories").fill("");

  // a type filter loads that type only
  await page.getByRole("tab", { name: "World" }).click();
  await expect(page.getByTestId("memory-legend")).toContainText(`${compactNumber(stats.kinds.world)} memories`);
  await page.waitForTimeout(2400);
  await shot(page, "36-memory-3d-filter");
  await page.getByRole("tab", { name: "All" }).click();

  expect(errors).toEqual([]);
  expect(writes).toEqual([]);
});

test("3D memory: keyboard, flat map toggle, reduced motion, paused when hidden", async ({
  page,
}) => {
  const writes = readOnly(page);
  await connect(page);
  await openMemory(page);
  const stage = page.getByTestId("constellation");

  // arrows turn, minus zooms out, zero resets
  await stage.focus();
  const a = await points(page);
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await page.waitForTimeout(700);
  const b = await points(page);
  expect(b.length).toBeGreaterThan(0);
  const moved = a.some((p) => {
    const q = b.find((o) => o.index === p.index);
    return q && Math.hypot(q.x - p.x, q.y - p.y) > 20;
  });
  expect(moved).toBe(true);
  const box = (await stage.boundingBox())!;
  const wide = await points(page);
  await page.keyboard.press("-");
  await page.waitForTimeout(900);
  expect(
    growth(wide, await points(page), box.x + box.width / 2, box.y + box.height / 2),
  ).toBeLessThan(0.9);
  await page.keyboard.press("0");
  await page.waitForTimeout(1200);
  // F shows the frame rate, and hides it again
  await page.keyboard.press("f");
  await expect(page.getByTestId("memory-fps")).toContainText(/\d+ fps/);
  await page.keyboard.press("f");
  await expect(page.getByTestId("memory-fps")).toHaveCount(0);

  // hidden page: the loop stops; visible again: it runs
  expect(await stageCall(page, "garyRunning")).toBe(true);
  await page.evaluate(() => {
    Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await page.waitForTimeout(400);
  expect(await stageCall(page, "garyRunning")).toBe(false);
  await page.evaluate(() => {
    Object.defineProperty(document, "hidden", { configurable: true, get: () => false });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await page.waitForTimeout(400);
  expect(await stageCall(page, "garyRunning")).toBe(true);

  // the flat map on request, and back; the choice is remembered
  await page.getByTestId("memory-view-toggle").click();
  await expect(page.locator('[data-view="3d"]')).toHaveCount(0);
  await expect(stage.locator("canvas")).toBeVisible();
  await shot(page, "37-memory-flat-chosen");
  await page.reload();
  await expect(page.getByTestId("memory-legend")).toBeVisible();
  await expect(page.locator('[data-view="3d"]')).toHaveCount(0);
  await page.getByTestId("memory-view-toggle").click();
  await expect(page.locator('[data-view="3d"] canvas')).toBeVisible();

  // less motion (Motion set to follow the system, and the system asking for less): no turning,
  // no breathing; the loop sleeps once the camera is still
  await page.evaluate(() => {
    localStorage.setItem("gary.motion", "system");
    window.dispatchEvent(new StorageEvent("storage", { key: "gary.motion", newValue: "system" }));
  });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.waitForTimeout(2500);
  expect(await stageCall(page, "garyRunning")).toBe(false);
  const c = await points(page);
  await page.waitForTimeout(1000);
  const d = await points(page);
  expect(
    Math.max(
      ...c.map((p) => {
        const q = d.find((o) => o.index === p.index);
        return q ? Math.hypot(q.x - p.x, q.y - p.y) : 0;
      }),
    ),
  ).toBeLessThan(1);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.evaluate(() => {
    localStorage.removeItem("gary.motion");
    window.dispatchEvent(new StorageEvent("storage", { key: "gary.motion", newValue: null }));
  });
  expect(writes).toEqual([]);
});

test("without WebGL the flat map shows, with a note", async ({ page }) => {
  await page.addInitScript(() => {
    const proto = HTMLCanvasElement.prototype as unknown as {
      getContext: (kind: string, ...rest: unknown[]) => unknown;
    };
    const original = proto.getContext;
    proto.getContext = function (this: HTMLCanvasElement, kind: string, ...rest: unknown[]) {
      return kind.startsWith("webgl") ? null : original.call(this, kind, ...rest);
    };
  });
  await connect(page);
  await page.locator(".rail").getByRole("button", { name: "Memory", exact: true }).click();
  await expect(page.getByTestId("memory-flat-note")).toContainText("WebGL");
  await expect(page.locator('[data-view="3d"]')).toHaveCount(0);
  await expect(page.getByTestId("memory-view-toggle")).toHaveCount(0);
  await expect(page.getByTestId("constellation").locator("canvas")).toBeVisible();
  await page.waitForTimeout(600);
  const all = await points(page);
  expect(all.length).toBeGreaterThan(0);
  const hub = all.reduce((x, y) => (y.links > x.links ? y : x));
  await page.mouse.click(hub.x, hub.y);
  await expect(page.getByTestId("memory-detail")).toBeVisible();
  await page.mouse.move(5, 300);
  await shot(page, "38-memory-no-webgl");
});

/** A made-up bank: clusters of memories, mostly linked inside their cluster. */
function fakeGraph(count: number) {
  let seed = 7;
  const random = () => {
    seed = (seed * 16807) % 2147483647;
    return seed / 2147483647;
  };
  const clusters = Math.max(4, Math.round(count / 40));
  const cluster = Array.from({ length: count }, () => Math.floor(random() * clusters));
  const edges: [number, number, number, number][] = [];
  const seen = new Set<string>();
  for (let i = 0; i < count; i++) {
    const many = 3 + Math.floor(random() * random() * 24);
    for (let k = 0; k < many; k++) {
      let j = Math.floor(random() * count);
      if (random() < 0.85) {
        // most links stay in the cluster
        for (let tries = 0; tries < 20 && cluster[j] !== cluster[i]; tries++) j = Math.floor(random() * count);
      }
      if (j === i) continue;
      const key = i < j ? `${i}:${j}` : `${j}:${i}`;
      if (seen.has(key)) continue;
      seen.add(key);
      edges.push([i, j, 0.2 + random() * 0.8, 1 + Math.floor(random() * 15)]);
    }
  }
  const degree = new Array(count).fill(0);
  for (const [i, j] of edges) {
    degree[i]++;
    degree[j]++;
  }
  const now = Date.now();
  const nodes = Array.from({ length: count }, (_, i) => ({
    id: `fake-${i}`,
    text: `Made-up memory ${i} in cluster ${cluster[i]}, for measuring the 3D view.`,
    fact_type: ["world", "experience", "observation"][i % 3],
    date: new Date(now - i * 3_600_000).toISOString(),
    mentioned_at: new Date(now - i * 3_600_000).toISOString(),
    occurred_start: null,
    entities: [],
    tags: [],
    proof_count: null,
    context: null,
    document_id: null,
    state: "valid",
    links: { semantic: degree[i], temporal: 0, entity: 0, causal: 0 },
  }));
  return { bank: "made-up", total: count, nodes, edges };
}

test("3D memory with 500 and 2000 memories (made-up graph)", async ({ page }) => {
  const results: Record<string, number> = {};
  await connect(page, false);
  for (const count of [500, 2000]) {
    const graph = fakeGraph(count);
    await page.unrouteAll();
    await page.route("**/v1/memory/graph?**", (route) =>
      route.fulfill({ contentType: "application/json", body: JSON.stringify(graph) }),
    );
    await page.goto("/#/home");
    await page.reload();
    await expect(page.getByTestId("sessions-table")).toBeVisible();
    const started = Date.now();
    await page.locator(".rail").getByRole("button", { name: "Memory", exact: true }).click();
    await expect(page.locator('[data-view="3d"] canvas')).toBeVisible({ timeout: 30_000 });
    await expect
      .poll(() =>
        page
          .getByTestId("constellation")
          .evaluate((el) => (el as unknown as { garyPoints: () => unknown[] }).garyPoints().length),
      )
      .toBe(count);
    results[`open_ms_${count}`] = Date.now() - started;
    await page.waitForTimeout(4000);
    const fps = (await stageCall(page, "garyFps")) as number;
    results[`fps_${count}`] = Math.round(fps * 10) / 10;
    expect(fps).toBeGreaterThan(0);
    await shot(page, `39-memory-3d-${count}`);
    // picking still works in a big cloud
    const all = await points(page);
    const hub = all.reduce((x, y) => (y.links > x.links ? y : x));
    await page.mouse.click(hub.x, hub.y);
    await expect(page.getByTestId("memory-detail")).toBeVisible();
    await page.waitForTimeout(1600);
    await shot(page, `40-memory-3d-${count}-selected`);
  }
  await page.unrouteAll();
  writeFileSync(join(SHOTS, "memory-3d-fps.json"), JSON.stringify(results, null, 2));
  console.log("3D memory, SwiftShader:", JSON.stringify(results));
});

test("a short video of the 3D view turning and breathing", async ({ browser }) => {
  const context = await browser.newContext({
    viewport: { width: 1280, height: 720 },
    colorScheme: "dark",
    recordVideo: { dir: join(SHOTS, "video"), size: { width: 1280, height: 720 } },
  });
  const page = await context.newPage();
  const writes = readOnly(page);
  await connect(page);
  await openMemory(page);
  await page.waitForTimeout(4000); // turning and breathing on its own
  const all = await points(page);
  const hub = all.reduce((x, y) => (y.links > x.links ? y : x));
  await page.mouse.move(hub.x, hub.y);
  await page.waitForTimeout(600);
  await page.mouse.click(hub.x, hub.y);
  await expect(page.getByTestId("memory-detail")).toBeVisible();
  await page.mouse.move(1270, 700);
  await page.waitForTimeout(4000); // the flight, and sparks along its links
  const video = page.video();
  await context.close();
  if (video) copyFileSync(await video.path(), join(SHOTS, "memory-3d.webm"));
  expect(writes).toEqual([]);
});
