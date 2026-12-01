/**
 * App round 4, phase 2: the Memory page shows EVERY memory of the
 * bank, kept in IndexedDB with Gary's ETag. Against a read-only daemon on a big bank:
 *  - the first open (nothing kept) reads the whole bank, lays it out in the Web Worker and
 *    draws all of it: the legend has no "of N";
 *  - going Home and back paints from memory with no new graph body;
 *  - a page reload paints from IndexedDB and Gary answers 304 (no body);
 *  - the drawing speed with every memory (SwiftShader draws WebGL on the CPU here, so the
 *    frame rates are far below a real GPU's).
 * Numbers go to all-memories.json in GARY_E2E_SHOTS.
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
test.use({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1 });
test.setTimeout(300_000);

interface GraphCall {
  status: number;
  bytes: number;
  url: string;
}

function watchGraph(page: Page): GraphCall[] {
  const calls: GraphCall[] = [];
  page.on("response", async (response) => {
    if (!response.url().includes("/v1/memory/graph") || response.request().method() !== "GET") return;
    let bytes = 0;
    try {
      bytes = (await response.body()).length;
    } catch {
      bytes = 0; // 304: no body
    }
    calls.push({ status: response.status(), bytes, url: response.url() });
  });
  return calls;
}

/** Go to the Memory page the way the rail does, and time (in the page) until it shows the
 * bank's numbers (its data) and until its 3D canvas exists (SwiftShader makes that slow here). */
async function openMemory(page: Page): Promise<{ dataMs: number; canvasMs: number }> {
  return page.evaluate(async () => {
    const start = performance.now();
    window.location.hash = "#/memory";
    let dataMs = -1;
    while (performance.now() - start < 120_000) {
      if (dataMs < 0 && document.querySelector('[data-testid="memory-legend"]'))
        dataMs = Math.round(performance.now() - start);
      if (dataMs >= 0 && document.querySelector('[data-testid="constellation"] canvas'))
        return { dataMs, canvasMs: Math.round(performance.now() - start) };
      await new Promise((r) => setTimeout(r, 2));
    }
    return { dataMs, canvasMs: -1 };
  });
}

async function legend(page: Page) {
  return (await page.getByTestId("memory-legend").innerText()).replace(/\s+/g, " ");
}

async function measures(page: Page) {
  return page.evaluate(() =>
    performance
      .getEntriesByType("measure")
      .filter((m) => m.name.startsWith("gary:"))
      .map((m) => ({ name: m.name, ms: Math.round(m.duration), count: (m as PerformanceMeasure).detail?.count })),
  );
}

async function fps(page: Page, ms = 6000) {
  const box = page.getByTestId("constellation");
  await page.waitForTimeout(ms);
  return box.evaluate((el) => Math.round(((el as unknown as { garyFps: () => number }).garyFps?.() ?? 0) * 10) / 10);
}

test("the Memory page draws every memory and opens again from what it kept", async ({ page }) => {
  const results: Record<string, unknown> = {};
  const calls = watchGraph(page);
  await page.goto("/");
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
  // nothing kept from an earlier run
  await page.evaluate(
    () =>
      new Promise<void>((resolve) => {
        const req = indexedDB.deleteDatabase("gary-cache");
        req.onsuccess = req.onerror = req.onblocked = () => resolve();
      }),
  );
  await page.reload();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
  await page.waitForTimeout(1500);
  const homeCalls = calls.length;

  // 1. the first open: the whole bank
  results.firstOpen = await openMemory(page);
  const first = await legend(page);
  results.firstLegend = first;
  expect(first).not.toMatch(/ of /); // every memory, not the newest N
  results.firstMeasures = await measures(page);
  results.memoryFps = await fps(page);
  await page.screenshot({ path: join(SHOTS, "memory-all-1600.png") });

  // 2. Home and back: from memory, no new body
  const before = calls.length;
  await page.evaluate(() => (window.location.hash = "#/"));
  await expect(page.getByTestId("home-memory")).toBeVisible();
  await page.waitForTimeout(2500);
  results.homeFps = await page
    .locator('[data-testid="home-memory"] [data-testid="memory-preview-3d"]')
    .evaluate((el) => (el as unknown as { garyFps?: () => number }).garyFps?.() ?? null)
    .catch(() => null);
  await page.screenshot({ path: join(SHOTS, "home-all-1600.png") });
  results.secondOpen = await openMemory(page);
  expect(await legend(page)).toBe(first);
  await page.waitForTimeout(3000);
  const again = calls.slice(before);
  results.secondOpenCalls = again;
  expect(again.every((c) => c.status === 304 || c.bytes === 0)).toBe(true);

  // 3. a reload: from IndexedDB, Gary says 304
  await page.evaluate(() => (window.location.hash = "#/"));
  await page.waitForTimeout(500);
  const beforeReload = calls.length;
  await page.reload();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
  results.reloadOpen = await openMemory(page);
  expect(await legend(page)).toBe(first);
  await page.waitForTimeout(3000);
  const reloaded = calls.slice(beforeReload).filter((c) => c.url.includes("limit=all"));
  results.reloadCalls = reloaded;
  results.reloadMeasures = await measures(page);
  expect(reloaded.length).toBeGreaterThan(0);
  expect(reloaded.every((c) => c.status === 304 && c.bytes === 0)).toBe(true);

  results.firstCalls = calls.slice(homeCalls, before);
  writeFileSync(join(SHOTS, "all-memories.json"), JSON.stringify(results, null, 2));
});
