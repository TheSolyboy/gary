/**
 * Phase B screens against real daemons: Jobs (with one real run on the model), Skills, Memory
 * (read only on the desk daemon's bank) and editing and deleting memories on a test bank.
 *
 *   GARY_E2E_URL / GARY_E2E_HOME          the desk daemon (memory read only)
 *   GARY_E2E_MEM_URL / GARY_E2E_MEM_HOME  a daemon whose bank may be written: its bank must be
 *                                          named in GARY_E2E_MEM_BANK (default gary-desk-test),
 *                                          or the edit test refuses to run
 *   GARY_E2E_SHOTS                         where the PNGs go
 */

import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME
  ? readFileSync(join(HOME, "serve.token"), "utf8").trim()
  : (process.env.GARY_E2E_TOKEN ?? "");
const MEM_URL = process.env.GARY_E2E_MEM_URL ?? "";
const MEM_HOME = process.env.GARY_E2E_MEM_HOME;
const MEM_TOKEN = MEM_HOME ? readFileSync(join(MEM_HOME, "serve.token"), "utf8").trim() : "";
const MEM_BANK = process.env.GARY_E2E_MEM_BANK ?? "gary-desk-test";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");

test.skip(!TOKEN, "set GARY_E2E_HOME (or GARY_E2E_TOKEN) to run against a real gary serve");
mkdirSync(SHOTS, { recursive: true });

async function shot(page: Page, name: string) {
  await page.waitForTimeout(500);
  await page.screenshot({ path: join(SHOTS, `${name}.png`) });
}

async function connect(page: Page, url = URL, token = TOKEN) {
  await page.goto("/");
  await expect(page.getByTestId("connect")).toBeVisible();
  await page.fill("#url", url);
  await page.fill("#token", token);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

async function api<T>(
  url: string,
  token: string,
  path: string,
  init: RequestInit = {},
): Promise<{ status: number; data: T }> {
  const response = await fetch(url + path, {
    ...init,
    headers: { Authorization: `Bearer ${token}`, ...(init.headers ?? {}) },
  });
  const text = await response.text();
  return { status: response.status, data: (text ? JSON.parse(text) : null) as T };
}

async function points(page: Page) {
  const stage = page.getByTestId("constellation");
  const box = (await stage.boundingBox())!;
  const list = await stage.evaluate((el) =>
    (el as unknown as { garyPoints: () => { x: number; y: number; links: number }[] }).garyPoints(),
  );
  // memories behind the camera (3D) come back far off the screen
  return list
    .map((p, index) => ({ ...p, index, x: box.x + p.x, y: box.y + p.y }))
    .filter((p) => p.x > box.x - 2000 && p.y > box.y - 2000);
}

/** The 3D view unfolds and settles for about two seconds after it gets its data. */
async function settle(page: Page) {
  await page.waitForTimeout(2200);
}

function rail(page: Page, label: string) {
  return page.locator(".rail").getByRole("button", { name: label, exact: true });
}

test("skills: the list and a rendered SKILL.md", async ({ page }) => {
  await connect(page);
  await rail(page, "Skills").click();
  const list = page.getByTestId("skills-list");
  await expect(list.locator(".skrow").first()).toBeVisible();
  const first = await list.locator(".skrow b").first().innerText();
  await expect(page.getByTestId("skill-detail").locator("h1").first()).toHaveText(first);
  await expect(page.getByTestId("skill-detail").locator(".md")).not.toBeEmpty();
  const rows = await list.locator(".skrow").count();
  if (rows > 1) {
    const second = list.locator(".skrow").nth(1);
    const name = await second.locator("b").innerText();
    await second.click();
    await expect(page.getByTestId("skill-detail").locator("h1").first()).toHaveText(name);
  }
  await shot(page, "11-skills");
  await page.getByLabel("Filter skills").fill("zzzz-nothing");
  await expect(list).toContainText("Nothing matches");
});

test("jobs: add, run now on the real model, read the output, edit, pause and delete", async ({
  page,
}) => {
  const name = `Desk check ${Date.now() % 100000}`;
  await connect(page);
  await rail(page, "Jobs").click();
  await expect(page.getByTestId("jobs-table")).toBeVisible();
  await page.getByTestId("new-job").click();
  const editor = page.getByTestId("job-editor");
  await editor.locator("#job-name").fill(name);
  await editor.getByRole("button", { name: "Every morning" }).click();
  await expect(editor).toContainText("every day at 07:00");
  await editor.locator("#job-schedule").fill("0 7 * * 1-5 x");
  await expect(page.getByTestId("save-job")).toBeDisabled();
  await editor.locator("#job-schedule").fill("61 7 * * *");
  await editor
    .locator("#job-prompt")
    .fill("Reply with exactly the two words: desk ok. Use no tools.");
  await page.getByTestId("save-job").click();
  await expect(page.getByTestId("job-error")).toContainText("schedule");
  await editor.getByRole("button", { name: "Every morning" }).click();
  await shot(page, "12-jobs-new");
  await page.getByTestId("save-job").click();

  const row = page.getByTestId("jobs-table").locator(".tr", { hasText: name });
  await expect(row).toBeVisible();
  await row.click();
  await expect(page.getByTestId("job-card")).toContainText("every day at 07:00");
  await expect(row).toContainText("never");

  await page.getByTestId("run-now").click();
  const run = page.getByTestId("job-run").first();
  await expect(run).toBeVisible({ timeout: 30_000 });
  await expect(row.locator(".chip.ok")).toBeVisible({ timeout: 150_000 });
  await run.locator(".rhead").click();
  await expect(page.getByTestId("run-output")).toContainText(/desk ok/i, { timeout: 30_000 });
  await shot(page, "13-jobs-run");

  await page.getByTestId("edit-job").click();
  await page.getByTestId("job-editor").getByRole("button", { name: "Weekdays" }).click();
  await page.getByTestId("save-job").click();
  await expect(row).toContainText("weekdays at 07:00");
  await page.getByTestId("job-card").getByRole("button", { name: "Pause" }).click();
  await expect(row).toContainText("paused");

  await page.getByTestId("delete-job").click();
  await expect(page.getByTestId("job-confirm")).toBeVisible();
  await shot(page, "14-jobs-delete-confirm");
  await page.getByTestId("job-delete-confirm").click();
  await expect(page.getByTestId("jobs-table").locator(".tr", { hasText: name })).toHaveCount(0);
});

test("memory: the constellation, tooltip, detail, search and filters (read only)", async ({
  page,
}) => {
  const stats = (
    await api<{ total: number; kinds: Record<string, number>; bank: string }>(
      URL,
      TOKEN,
      "/v1/memory/stats",
    )
  ).data;
  test.skip(!stats?.total, "the desk daemon's memory is empty or off");
  // Nothing in this test writes; it never clicks Save or Delete.
  const writes: string[] = [];
  page.on("request", (request) => {
    if (
      ["PATCH", "DELETE", "PUT"].includes(request.method()) &&
      request.url().includes("/v1/memory")
    ) {
      writes.push(request.url());
    }
  });

  await connect(page);
  await rail(page, "Memory").click();
  const legend = page.getByTestId("memory-legend");
  await expect(legend).toContainText(`${Math.min(stats.total, 500)}`);
  await settle(page);
  await expect(page.getByTestId("memory-stats")).toContainText(String(stats.total));
  await shot(page, "15-memory");

  const all = await points(page);
  const hub = all.reduce((a, b) => (b.links > a.links ? b : a));
  await page.mouse.move(hub.x, hub.y);
  const tip = page.getByTestId("memory-tooltip");
  await expect(tip).toHaveCSS("opacity", "1");
  await expect(tip).toContainText("click to open");
  await shot(page, "16-memory-tooltip");

  await page.mouse.click(hub.x, hub.y);
  const detail = page.getByTestId("memory-detail");
  await expect(detail).toBeVisible();
  await expect(page.getByTestId("memory-links")).toContainText(/semantic|temporal|entity|causal/i);
  await page.mouse.move(5, 300);
  await shot(page, "17-memory-detail");

  // a link in the panel opens that memory
  const before = await page.getByTestId("memory-text").innerText();
  await page.getByTestId("memory-links").locator(".lrow").first().click();
  await expect(page.getByTestId("memory-text")).not.toHaveText(before);

  // zoom with the wheel, then reset the view
  await page.getByRole("button", { name: "Reset view" }).click();
  await settle(page);
  const whole = await points(page);
  const middle = (await page.getByTestId("constellation").boundingBox())!;
  await page.mouse.move(middle.x + middle.width / 2, middle.y + middle.height / 2);
  for (let i = 0; i < 4; i++) {
    await page.mouse.wheel(0, -120);
    await page.waitForTimeout(200);
  }
  await page.waitForTimeout(1200);
  // the same memories have moved away from the middle (3D or flat)
  const zoomed = await points(page);
  const cx = middle.x + middle.width / 2;
  const cy = middle.y + middle.height / 2;
  const ratios = whole
    .map((p) => {
      const q = zoomed.find((other) => other.index === p.index);
      const from = Math.hypot(p.x - cx, p.y - cy);
      return q && from > 20 ? Math.hypot(q.x - cx, q.y - cy) / from : null;
    })
    .filter((r): r is number => r !== null)
    .sort((x, y) => x - y);
  expect(ratios[Math.floor(ratios.length / 2)]).toBeGreaterThan(1.12);
  await page.getByRole("button", { name: "Reset view" }).click();
  await page.keyboard.press("Escape");

  // search lights up matches across the bank
  const word = process.env.GARY_E2E_MEMORY_WORD ?? "Benny";
  await page.getByLabel("Search memories").fill(word);
  const matches = page.getByTestId("memory-matches");
  await expect(matches.locator(".mrow").first()).toBeVisible();
  await expect(legend).toContainText("match");
  await page.mouse.move(5, 300);
  await shot(page, "18-memory-search");
  await matches.locator(".mrow").first().click();
  await expect(detail).toContainText(new RegExp(word, "i"));
  await page.getByTestId("back-to-matches").click();
  await expect(matches).toBeVisible();
  await page.getByLabel("Search memories").fill("");

  // filter by type: the count follows the bank's own numbers
  await page.getByRole("tab", { name: "World" }).click();
  await expect(legend).toContainText(`${Math.min(stats.kinds.world, 500)} `);

  // filter by session: the memories saved from one session
  await page.getByRole("tab", { name: "All" }).click();
  const page1 = (
    await api<{ items: { tags: string[] }[] }>(URL, TOKEN, "/v1/memory/memories?limit=50")
  ).data;
  const tag = page1.items.flatMap((item) => item.tags).find((t) => t.startsWith("session:"));
  if (tag) {
    const session = tag.slice("session:".length);
    const count = (
      await api<{ total: number }>(
        URL,
        TOKEN,
        `/v1/memory/memories?limit=1&session=${encodeURIComponent(session)}`,
      )
    ).data.total;
    await page.goto(`/#/memory/${encodeURIComponent(session)}`);
    await expect(page.getByTestId("session-filter")).toHaveClass(/on/);
    await expect(legend).toContainText(`${count} `);
    await shot(page, "19-memory-session");
  }
  expect(writes).toEqual([]);
});

test("memory: edit and delete on the test bank", async ({ page }) => {
  test.skip(
    !MEM_URL || !MEM_TOKEN,
    "set GARY_E2E_MEM_URL and GARY_E2E_MEM_HOME for a writable test bank",
  );
  const stats = (await api<{ bank: string; total: number }>(MEM_URL, MEM_TOKEN, "/v1/memory/stats"))
    .data;
  // Never write to a bank that is not the named test bank.
  expect(stats.bank).toBe(MEM_BANK);
  expect(["gary", "hermes"]).not.toContain(stats.bank);
  const listed = (
    await api<{ items: { id: string; text: string; fact_type: string }[] }>(
      MEM_URL,
      MEM_TOKEN,
      "/v1/memory/memories?limit=100&type=world",
    )
  ).data.items;
  const target = listed.find((m) => m.text.includes("Atlas")) ?? listed[0];
  expect(target).toBeTruthy();

  await connect(page, MEM_URL, MEM_TOKEN);
  await rail(page, "Memory").click();
  await expect(page.getByTestId("memory-legend")).toBeVisible();
  await page.getByLabel("Search memories").fill(target.text.split(" ").slice(0, 3).join(" "));
  const matches = page.getByTestId("memory-matches");
  await matches.locator(".mrow", { hasText: "world" }).first().click();
  const detail = page.getByTestId("memory-detail");
  await expect(detail).toBeVisible();
  const id = (await detail.locator(".msec.meta b.mono").last().getAttribute("title"))!;
  expect(id).toBeTruthy();

  await page.getByTestId("memory-edit-button").click();
  const box = page.getByLabel("Memory text");
  const edited = `${(await box.inputValue()).split(" | ")[0]} (edited in the desktop e2e)`;
  await box.fill(edited);
  await page.getByLabel("Entities").fill("Atlas, Coolify");
  await shot(page, "20-memory-edit");
  await page.getByTestId("memory-save").click();
  await expect(page.getByTestId("memory-text")).toContainText("edited in the desktop e2e", {
    timeout: 30_000,
  });
  const after = await api<{ text: string; entities: string[] }>(
    MEM_URL,
    MEM_TOKEN,
    `/v1/memory/memories/${id}`,
  );
  expect(after.data.text).toBe(edited);
  expect([...after.data.entities].sort()).toEqual(["Atlas", "Coolify"]);

  await page.getByTestId("memory-delete").click();
  await expect(page.getByTestId("memory-confirm")).toBeVisible();
  await shot(page, "21-memory-delete-confirm");
  await page.getByTestId("memory-delete-confirm").click();
  await expect(detail).toHaveCount(0);
  // Hindsight keeps it in its archive as invalidated; it is gone from the lists and the graph
  const archived = await api<{ state: string }>(MEM_URL, MEM_TOKEN, `/v1/memory/memories/${id}`);
  expect(archived.data.state).toBe("invalidated");
  const ids = (
    await api<{ items: { id: string }[] }>(MEM_URL, MEM_TOKEN, "/v1/memory/memories?limit=100")
  ).data.items.map((m) => m.id);
  expect(ids).not.toContain(id);

  // an observation cannot be changed: the panel says so instead of offering the buttons
  await page.getByLabel("Search memories").fill("");
  await page.getByRole("tab", { name: "Observation" }).click();
  const obs = await points(page);
  if (obs.length) {
    await page.mouse.click(obs[0].x, obs[0].y);
    await expect(detail).toContainText("Observations are drawn from other memories");
    await expect(page.getByTestId("memory-delete")).toHaveCount(0);
  }
});

test("settings: connection, transport, keys and about", async ({ page }) => {
  await connect(page);
  await page.getByRole("button", { name: "Settings" }).first().click();
  await page.getByTestId("settings-nav-connection").click();
  await expect(page.getByTestId("settings-link")).toContainText("browser fetch");
  await expect(page.getByTestId("settings-link")).toContainText("API level");
  await shot(page, "22-settings");
});
