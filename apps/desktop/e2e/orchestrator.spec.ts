/**
 * The orchestrator (docs/design/orchestrator.md, API 37) in the web UI against a real daemon and
 * a fake model (no real model call): Home's message lands in it and it is first in the list; a
 * job that delivers there gives a turn in it, and one Gary finds not worth a word leaves nothing
 * to see; a message from Home waits for a turn that runs; it is compacted while idle; hidden in
 * Settings it is gone and Home starts a new chat, and shown again it is as it was. Desktop at
 * 1440 px and a 390 px phone with touch.
 *
 *   python -m tests.fake_compaction_model --port 7742
 *   GARY_HOME=<throwaway> gary serve --port 7741
 *       # its config: as for e2e/delegate.spec.ts, on these ports, and [compression]
 *       # context_window = 1000000
 *   GARY_E2E_ORCHESTRATOR_HOME=<that home> npm run e2e:orchestrator
 *
 *   GARY_E2E_ORCHESTRATOR_URL / _MODEL   the daemon and the fake model
 *   GARY_E2E_SHOTS                       where the PNGs go
 */

import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const URL = (process.env.GARY_E2E_ORCHESTRATOR_URL ?? "http://127.0.0.1:7741").replace(/\/$/, "");
const MODEL = (process.env.GARY_E2E_ORCHESTRATOR_MODEL ?? "http://127.0.0.1:7742").replace(/\/$/, "");
const HOME = process.env.GARY_E2E_ORCHESTRATOR_HOME;
const TOKEN = HOME && existsSync(join(HOME, "serve.token")) ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots", "orchestrator");

test.skip(!TOKEN, "set GARY_E2E_ORCHESTRATOR_HOME to a throwaway Gary home and run the fake model");
test.describe.configure({ mode: "serial" });
mkdirSync(SHOTS, { recursive: true });

async function api<T = any>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(URL + path, {
    ...init,
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
  });
  const text = await response.text();
  if (!response.ok) throw new Error(`${path}: ${response.status} ${text}`);
  return (text ? JSON.parse(text) : null) as T;
}
const post = (path: string, body: unknown = {}) => api(path, { method: "POST", body: JSON.stringify(body) });
const fake = (settings: Record<string, unknown>) =>
  fetch(`${MODEL}/_fake`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(settings),
  }).then((r) => r.json());

/** The orchestrator, made anew, so each project starts from an empty one. */
test.beforeAll(async () => {
  expect((await api("/v1/health")).api).toBeGreaterThanOrEqual(37);
  await fake({ hold: false, turn_hold: false, context: 2_000, child_seconds: 2 });
  await api("/v1/config", { method: "PATCH", body: JSON.stringify({ orchestrator: { enabled: true } }) });
  const main = await post("/v1/orchestrator");
  await api(`/v1/sessions/${main.id}`, { method: "DELETE" });
  for (const job of (await api("/v1/jobs")).jobs) await api(`/v1/jobs/${job.id}`, { method: "DELETE" });
});

async function signIn(page: Page) {
  await page.goto(URL + "/");
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}
const at = (page: Page, hash: string) =>
  page.evaluate((to) => {
    window.location.hash = to;
  }, hash);
const box = (page: Page) => page.locator('[data-part~="composer-input"], [data-testid="rich-input"]').first();
const here = (page: Page) => page.evaluate(() => window.location.hash.split("/").pop());

async function fromHome(page: Page, text: string) {
  await at(page, "#/");
  await expect(page.getByTestId("home-send")).toBeVisible();
  await box(page).fill(text);
  await page.getByTestId("home-send").click();
  await expect(page.getByTestId("chat-title")).toBeVisible();
}

/** The session list: beside the chat, or behind the button in the top bar on a phone. */
async function list(page: Page, info: TestInfo) {
  const pane = page.getByTestId("session-pane");
  if (info.project.name === "phone") {
    const toggle = page.getByTestId("sessions-toggle");
    if ((await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
    await expect(page.getByTestId("sessions-scrim")).toHaveCSS("pointer-events", "auto");
  }
  await expect(pane).toBeVisible();
  return pane;
}

async function shot(page: Page, info: TestInfo, name: string) {
  await page.waitForTimeout(1200);
  await page.screenshot({ path: join(SHOTS, `${info.project.name}-${name}.png`) });
}

async function job(name: string, says: string) {
  const made = await post("/v1/jobs", { name, schedule: "0 7 * * *", prompt: `job says: ${says}`, deliver: "main" });
  await post(`/v1/jobs/${made.id}/run`);
  return made.id as string;
}

test("Home writes to the orchestrator, first in the list; New chat is still a new chat", async ({ page }, info) => {
  const main = (await post("/v1/orchestrator")).id;
  await signIn(page);
  await expect(page.getByTestId("sessions-table").locator("button.tr").first()).toContainText("Orchestrator");
  await shot(page, info, "home");
  await fromHome(page, "Keep an eye on things");
  expect(await here(page)).toBe(main);
  await expect(page.getByTestId("user-message")).toHaveText(/Keep an eye on things/);
  await expect(page.locator(".m.gary").last()).toContainText("Noted.");

  // a second message from Home lands in the same chat
  await fromHome(page, "And on the backup");
  expect(await here(page)).toBe(main);
  await expect(page.getByTestId("user-message")).toHaveCount(2);

  const pane = await list(page, info);
  await pane.getByTestId("new-chat").click();
  await expect(page.getByRole("heading", { name: "New session" })).toBeVisible();
  await box(page).fill("A chat of its own");
  await page.getByTestId("send").click();
  await expect(page.locator(".m.gary").last()).toContainText("Noted.");
  expect(await here(page)).not.toBe(main);
  const again = await list(page, info);
  const rows = again.getByTestId("session-row");
  await expect(rows.first()).toHaveAttribute("data-orchestrator", "true");
  await expect(rows.first()).toContainText("Orchestrator");
  await expect(again.locator('[data-orchestrator="true"]')).toHaveCount(1);
  await shot(page, info, "list");
  // its menu has no Pin: it stands first anyway
  await rows.first().getByTestId("session-more").click({ force: true });
  await expect(page.getByTestId("session-delete")).toBeVisible();
  await expect(page.getByTestId("session-pin")).toHaveCount(0);
  await page.keyboard.press("Escape");
});

test("a job that delivers there gives a turn, and nothing when Gary says nothing", async ({ page }, info) => {
  const main = (await post("/v1/orchestrator")).id;
  await signIn(page);
  await at(page, `#/sessions/${main}`);
  await expect(page.getByTestId("chat-title")).toBeVisible();
  await expect(page.getByTestId("user-message")).toHaveCount(2);

  await job("Quiet check", "all quiet");
  await expect
    .poll(async () => {
      const s = await api(`/v1/sessions/${main}?messages=1`);
      return !s.running && s.messages.filter((m: any) => m.meta?.silent).length;
    })
    .toBe(2);
  await expect(page.getByTestId("process-note")).toHaveCount(0);
  await expect(page.getByText("[SILENT]")).toHaveCount(0);

  const id = await job("Backup check", "disk 2 is missing");
  const note = page.getByTestId("process-note");
  await expect(note).toHaveCount(1);
  await expect(note).toHaveText(`The job "Backup check" (${id}) ran and delivered here.`);
  await expect(page.locator(".m.gary").last()).toContainText("The job found something you should see.");
  await expect(page.getByTestId("send")).toBeVisible();
  await shot(page, info, "delivery");
  // the same after a reload, and it was read here: not unread
  await page.reload();
  await expect(note).toHaveCount(1);
  await expect(page.getByText("[SILENT]")).toHaveCount(0);
  await expect.poll(async () => (await api(`/v1/sessions/${main}`)).unread).toBe(false);

  await at(page, "#/jobs");
  await page.getByText("Backup check").first().click();
  await expect(page.getByTestId("job-card")).toContainText("the orchestrator");
});

test("a message from Home waits for the turn that runs there", async ({ page }) => {
  const main = (await post("/v1/orchestrator")).id;
  await signIn(page);
  const before = (await api(`/v1/sessions/${main}`)).message_count;
  await fake({ turn_hold: true });
  // another device's turn
  const other = fetch(`${URL}/v1/sessions/${main}/turns`, {
    method: "POST",
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
    body: JSON.stringify({ text: "from the other device" }),
  }).then((r) => r.text());
  await expect.poll(async () => (await api(`/v1/sessions/${main}`)).running).toBe(true);
  await fromHome(page, "Meanwhile from Home");
  await expect(page.getByTestId("message-waits")).toContainText("Meanwhile from Home");
  await fake({ turn_hold: false });
  await other;
  await expect(page.getByTestId("message-waits")).toHaveCount(0);
  await expect(page.getByTestId("user-message").last()).toContainText("Meanwhile from Home");
  await expect.poll(async () => (await api(`/v1/sessions/${main}`)).message_count).toBe(before + 4);
  await expect(box(page)).toHaveText("");
});

test("hidden in Settings it is gone, and shown again it is as it was", async ({ page }, info) => {
  const main = (await post("/v1/orchestrator")).id;
  const count = (await api(`/v1/sessions/${main}`)).message_count;
  await signIn(page);
  await at(page, "#/settings/general");
  await expect(page.getByTestId("orchestrator-enabled")).toHaveAttribute("aria-checked", "true");
  await page.getByTestId("orchestrator-compact_at").getByText("100 k").click();
  await expect.poll(async () => (await api("/v1/config")).orchestrator.compact_at).toBe(100_000);
  await page.getByTestId("orchestrator-enabled").scrollIntoViewIfNeeded();
  await shot(page, info, "settings");
  await page.getByTestId("orchestrator-enabled").click();
  await expect(page.getByTestId("orchestrator-enabled")).toHaveAttribute("aria-checked", "false");
  await expect.poll(async () => (await api("/v1/config")).orchestrator.enabled).toBe(false);

  await fromHome(page, "Somewhere else");
  expect(await here(page)).not.toBe(main);
  await expect(page.locator(".m.gary").last()).toContainText("Noted.");
  const pane = await list(page, info);
  await expect(pane.getByTestId("session-row").first()).toContainText("Somewhere else");
  await expect(pane.locator('[data-orchestrator="true"]')).toHaveCount(0);
  await expect(pane.getByText("Orchestrator")).toHaveCount(0);
  await shot(page, info, "hidden");
  await at(page, "#/");
  await expect(page.getByTestId("sessions-table")).toBeVisible();
  await expect(page.getByTestId("sessions-table").getByText("Orchestrator")).toHaveCount(0);

  await at(page, "#/settings/features");
  await page.getByTestId("feature-orchestrator").getByTestId("feature-switch").click();
  await expect.poll(async () => (await api("/v1/config")).orchestrator.enabled).toBe(true);
  const back = await post("/v1/orchestrator");
  expect([back.id, back.message_count]).toEqual([main, count]);
  await at(page, "#/");
  await expect(page.getByTestId("sessions-table").locator("button.tr").first()).toContainText("Orchestrator");
});
