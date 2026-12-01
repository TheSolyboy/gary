/**
 * Home's Memory band against the desk daemon (its memory is only read), in the desktop app's
 * UI: the numbers match the daemon, the picture turns and sleeps off screen or with reduced
 * motion, the range switch, the latest documents and where they lead, the flat picture without
 * WebGL, and one plain line (no empty boxes) when memory is off or does not answer.
 *
 *   GARY_E2E_URL / GARY_E2E_HOME   the desk daemon
 *   GARY_E2E_SHOTS                 where the PNGs go
 */

import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME
  ? readFileSync(join(HOME, "serve.token"), "utf8").trim()
  : (process.env.GARY_E2E_TOKEN ?? "");
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");

test.skip(!TOKEN, "set GARY_E2E_HOME (or GARY_E2E_TOKEN) to run against a real gary serve");
mkdirSync(SHOTS, { recursive: true });

async function api<T>(path: string): Promise<T> {
  const response = await fetch(URL + path, { headers: { Authorization: `Bearer ${TOKEN}` } });
  expect(response.status, path).toBe(200);
  return (await response.json()) as T;
}

async function connect(page: Page) {
  await page.goto("/");
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

/** Every request that is not a read. Home must make none. */
function writes(page: Page): string[] {
  const seen: string[] = [];
  page.on("request", (request) => {
    if (!["GET", "HEAD", "OPTIONS"].includes(request.method())) {
      seen.push(`${request.method()} ${request.url()}`);
    }
  });
  return seen;
}

async function scrollHome(page: Page, to: "top" | "bottom") {
  await page.locator(".hscroll").waitFor();
  await page.evaluate((where) => {
    const box = document.querySelector(".hscroll")!;
    box.scrollTop = where === "top" ? 0 : box.scrollHeight;
  }, to);
  await page.waitForTimeout(700);
}

const running = (page: Page) =>
  page
    .getByTestId("memory-preview-3d")
    .evaluate((el) => (el as unknown as { garyRunning: () => boolean }).garyRunning());

type Stats = {
  total: number;
  documents: number;
  links: number;
  kinds: Record<string, number>;
  links_by_type: Record<string, number>;
};

test("Home's memory band: real numbers, the picture, the range and the documents (read only)", async ({
  page,
}) => {
  const written = writes(page);
  const stats = await api<Stats>("/v1/memory/stats");
  const docs = await api<{ items: { id: string; session: string | null; gary_session: boolean }[]; total: number }>(
    "/v1/memory/documents?limit=4",
  );
  await connect(page);
  const band = page.getByTestId("home-memory");
  await expect(band).toBeVisible();
  await scrollHome(page, "bottom");

  // the numbers are the daemon's
  const cloud = page.getByTestId("home-memory-cloud");
  // the app's compactNumber (lib/strings.ts), millions too: a big bank has over a million links
  const fmt = (n: number) =>
    n >= 1_000_000
      ? `${(n / 1_000_000).toFixed(1)} M`
      : n >= 10_000
        ? `${Math.round(n / 1000)} k`
        : n >= 1000
          ? `${(n / 1000).toFixed(1)} k`
          : String(n);
  await expect(cloud.locator(".hm-num b").nth(0)).toHaveText(fmt(stats.total));
  await expect(cloud.locator(".hm-num b").nth(1)).toHaveText(fmt(stats.documents));
  await expect(cloud.locator(".hm-num b").nth(2)).toHaveText(fmt(stats.links));
  const mix = page.getByTestId("home-memory-mix");
  for (const kind of ["world", "experience", "observation"]) {
    await expect(mix.locator(".hm-legend > div", { hasText: kind }).locator("b")).toHaveText(
      fmt(stats.kinds[kind]),
    );
  }
  for (const link of ["semantic", "temporal", "entity", "causal"]) {
    await expect(mix.locator(".hm-legend > div", { hasText: link }).locator("b")).toHaveText(
      fmt(stats.links_by_type[link]),
    );
  }

  // the picture loads after Home, turns while on screen and sleeps when scrolled away
  await expect(page.getByTestId("memory-preview-3d").locator("canvas")).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(1500);
  expect(await running(page)).toBe(true);
  await page.screenshot({ path: join(SHOTS, "home-memory-1240.png") });
  await scrollHome(page, "top");
  const below = await page
    .getByTestId("home-memory-cloud")
    .evaluate((el) => el.getBoundingClientRect().top > window.innerHeight);
  if (below) expect(await running(page)).toBe(false);
  await scrollHome(page, "bottom");
  expect(await running(page)).toBe(true);

  // the range: one column per bucket, at most 30
  const time = page.getByTestId("home-memory-time");
  for (const period of ["1d", "30d", "90d", "7d"]) {
    const answer = page.waitForResponse((r) => r.url().includes(`/v1/memory/timeseries?period=${period}`));
    await time.getByRole("tab", { name: period }).click();
    const body = (await (await answer).json()) as { buckets: { world: number; experience: number; observation: number }[] };
    await expect(time.locator(".hm-col")).toHaveCount(Math.min(body.buckets.length, 30));
    const total = body.buckets.reduce((a, b) => a + b.world + b.experience + b.observation, 0);
    await expect(time.locator(".hm-total b")).toHaveText(fmt(total));
  }

  // the latest documents, and where one leads
  const rows = page.getByTestId("home-memory-docs").locator(".hm-doc");
  await expect(rows).toHaveCount(Math.min(4, docs.total));
  if (docs.items.length) {
    const first = docs.items[0];
    await rows.first().click();
    if (first.gary_session) await expect(page).toHaveURL(new RegExp(`#/chat/${first.session ?? first.id}`));
    else {
      await expect(page).toHaveURL(new RegExp(`#/memory/${encodeURIComponent(first.session ?? "")}`));
      await expect(page.getByTestId("constellation")).toBeVisible({ timeout: 30_000 });
    }
    await page.locator(".rail").getByRole("button", { name: "Home", exact: true }).click();
    await expect(page.getByTestId("home-memory-cloud")).toBeVisible();
    await scrollHome(page, "bottom");
  }

  // the picture opens Memory
  await page.getByTestId("home-memory-cloud").click();
  await expect(page).toHaveURL(/#\/memory/);
  expect(written).toEqual([]);
});

test("Home's memory picture is a still frame with reduced motion", async ({ page }) => {
  // Motion set to follow the system, and the system asking for less
  await page.addInitScript(() => localStorage.setItem("gary.motion", "system"));
  await page.emulateMedia({ reducedMotion: "reduce" });
  await connect(page);
  await scrollHome(page, "bottom");
  await expect(page.getByTestId("memory-preview-3d").locator("canvas")).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(2000);
  expect(await running(page)).toBe(false);
});

test("Home's memory picture is the flat map without WebGL", async ({ page }) => {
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
  await scrollHome(page, "bottom");
  await expect(page.getByTestId("memory-preview-flat").locator("canvas")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("memory-preview-3d")).toHaveCount(0);
});

test("Home says in one line when memory is off or down, and shows a pending consolidation", async ({
  page,
}) => {
  // off: the daemon's status says so
  await page.route("**/v1/status", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), memory: false } });
  });
  await connect(page);
  await expect(page.getByTestId("home-memory-note")).toContainText("Memory is off");
  await expect(page.locator(".mband")).toHaveCount(0);
  await page.unroute("**/v1/status");

  // down: the daemon's own line
  await page.route("**/v1/memory/stats", (route) =>
    route.fulfill({
      status: 503,
      json: { error: "Hindsight at http://127.0.0.1:7318 does not answer. Start it and try again.", reason: "down" },
    }),
  );
  await page.reload();
  await expect(page.getByTestId("home-memory-note")).toContainText("does not answer");
  await expect(page.locator(".mband")).toHaveCount(0);
  await page.unroute("**/v1/memory/stats");

  // a consolidation waiting: a chip, only then
  await page.route("**/v1/memory/stats", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), pending_consolidation: 12 } });
  });
  await page.reload();
  await expect(page.getByTestId("home-memory-pending")).toHaveText(/consolidating 12/);
  await page.unroute("**/v1/memory/stats");
  await page.reload();
  await expect(page.getByTestId("home-memory-cloud")).toBeVisible();
  await expect(page.getByTestId("home-memory-pending")).toHaveCount(0);
});
