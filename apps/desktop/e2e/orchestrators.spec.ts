/**
 * Orchestrators (docs/design/orchestrator.md, API 40) in the web UI against a real daemon and a fake
 * model (no real model call): the empty page, two made in the dialog, work given to each and each
 * panel with its own sessions only, a session opened beside the list, those sessions in no list of
 * chats but found by a search, settings kept over a reload, Home's choice of where a message goes,
 * resolve and reopen, old links, archive, delete, and the feature off. Desktop at 1440 px and a
 * 390 px phone with touch.
 *
 *   the daemon, the fake model and the home as for e2e/gary.spec.ts
 *   GARY_E2E_GARY_HOME=<that home> npm run e2e:orchestrators
 *
 *   GARY_E2E_GARY_URL / _MODEL   the daemon and the fake model
 *   GARY_E2E_SHOTS               where the PNGs go, named with GARY_E2E_THEME_NAME ("dark")
 */

import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { faults } from "./look";

const URL = (process.env.GARY_E2E_GARY_URL ?? "http://127.0.0.1:7771").replace(/\/$/, "");
const MODEL = (process.env.GARY_E2E_GARY_MODEL ?? "http://127.0.0.1:7772").replace(/\/$/, "");
const HOME = process.env.GARY_E2E_GARY_HOME;
const TOKEN = HOME && existsSync(join(HOME, "serve.token")) ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots", "orchestrators");
/** Where the first one's sessions start: a real folder of the throwaway home. */
const FOLDER = join(HOME ?? "/tmp", "house");

test.skip(!TOKEN, "set GARY_E2E_GARY_HOME to a throwaway Gary home and run the fake model");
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
const all = async () => (await api("/v1/orchestrators?archived=1")).orchestrators as any[];
const byName = async (name: string) => (await all()).find((one) => one.name === name);

const begin = (title: string, agent: string, message: string) => ({
  name: "sessions",
  arguments: { action: "start", title, agent, message },
});
/** Harmless even if a session really runs it: `pg-switch` is no program, and waits for approval. */
const RULES = [
  // before the rest: every message to an orchestrator also lists what it gave its sessions, and the
  // fake model takes the first rule whose words are anywhere in the message
  { when: "Water the lawn", says: "Noted: the lawn is watered on Fridays." },
  { when: "Check this machine", says: "Plenty of RAM and disk." },
  { when: '[Gary note] The job "Backup check"', says: "Disk 2 is missing from the backup." },
  { when: "[Gary note] Your sessions reported", says: "The database waits for you. The rest is in hand." },
  {
    when: "Get the house in order",
    first: "I'll split that into four.",
    calls: [
      begin("Fix the nightly backup", "percival", "The nightly backup failed. Find out why and fix it."),
      begin("Upgrade the database", "percival", "Upgrade PostgreSQL from 16 to 17. Take a full dump first."),
      begin("Rename the invoices", "gary", "Rename the scanned invoices to date, sender and amount."),
      begin("Sort the photos", "merlin", "Sort the holiday photos by place."),
    ],
    says: "They are at work.",
  },
  {
    when: "Plan the beds",
    first: "One session is enough for that.",
    calls: [begin("Plan the garden beds", "merlin", "Draw up what to sow in each bed, by month.")],
    says: "It is on its way.",
  },
  {
    when: "Draw up what to sow",
    calls: [
      {
        name: "artifact",
        arguments: { action: "create", title: "What to sow, by month", kind: "markdown", content: "# March\n\nPeas and spinach." },
      },
    ],
    says: "**Done.** Peas and spinach first, in `March`.\n\nThe rest is in the plan.",
  },
  {
    when: "The nightly backup failed",
    says: "**Works again.** The disk was renamed, so it copied to a place that was gone.",
    seconds: 1,
  },
  {
    when: "Upgrade PostgreSQL",
    first: "The dump is good. Only the switch is left.",
    calls: [{ name: "terminal", arguments: { command: "pg-switch --to 17" } }],
    says: "Restarted.",
  },
  { when: "Rename the scanned invoices", says: "All 48 are renamed.", seconds: 600 },
  { when: "Sort the holiday photos", error: true, says: "" },
  { when: 'The job "Watch the router"', says: "The router is back. I started the tunnel again." },
  { when: "Is the router up?", says: "It answers again, after 3 minutes." },
  { when: "Fix the tunnel", says: "The tunnel waits for the router." },
];

test.beforeAll(async () => {
  mkdirSync(FOLDER, { recursive: true });
  expect((await api("/v1/health")).api).toBeGreaterThanOrEqual(40);
  await fetch(`${MODEL}/_fake`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rules: RULES, hold: false, turn_hold: false, context: 2_000 }),
  });
  for (const one of await all()) await api(`/v1/orchestrators/${one.id}`, { method: "DELETE" });
  for (const s of (await api("/v1/sessions?limit=100")).sessions) {
    await post(`/v1/sessions/${s.id}/interrupt`);
    await api(`/v1/sessions/${s.id}`, { method: "DELETE" }).catch(() => undefined);
  }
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
const phone = (info: TestInfo) => info.project.name === "phone";
const nav = (page: Page, info: TestInfo) => page.getByTestId(phone(info) ? "tabbar" : "rail");

/** The list on the left: beside the conversation, or behind the button in the top bar on a phone. */
async function list(page: Page, info: TestInfo, pane = "orchestrator-pane") {
  const toggle = page.getByTestId("sessions-toggle");
  if (phone(info) && (await toggle.count()) && (await toggle.getAttribute("aria-expanded")) !== "true") {
    await toggle.click();
    await expect(page.getByTestId("sessions-scrim")).toHaveCSS("pointer-events", "auto");
  }
  await expect(page.getByTestId(pane)).toBeVisible();
  return page.getByTestId(pane);
}
const shutList = async (page: Page, info: TestInfo) => {
  if (phone(info)) await page.getByTestId("sessions-scrim").click({ position: { x: 370, y: 400 } });
};
async function panel(page: Page, info: TestInfo) {
  if (phone(info) && !(await page.locator(".side-open").count())) await page.getByTestId("made-toggle").click();
  await expect(page.getByTestId("made-panel")).toBeVisible();
  return page.getByTestId("made-panel");
}
const shutPanel = async (page: Page, info: TestInfo) => {
  if (phone(info)) await page.getByTestId("made-close").click();
};
const group = (page: Page, state: string) => page.getByTestId("made-panel").locator(`[data-state="${state}"]`).getByTestId("made-row");
const rowOf = (page: Page, name: string) => page.getByTestId("orchestrator-row").filter({ hasText: name });

async function say(page: Page, text: string) {
  await page.locator('[data-part~="composer-input"], [data-testid="rich-input"]').first().fill(text);
  await page.getByTestId("send").click();
}

/** A picture, and what a pair of eyes would catch on it (e2e/look.ts). */
async function shot(page: Page, info: TestInfo, name: string) {
  await page.waitForTimeout(900);
  const theme = process.env.GARY_E2E_THEME_NAME ?? "dark";
  await page.screenshot({ path: join(SHOTS, `${info.project.name}-${theme}-${name}.png`) });
  expect.soft(await page.evaluate(faults), `${name}: what is wrong on screen`).toEqual([]);
}

test("without one the page says what it is for, and makes the first", async ({ page }, info) => {
  for (const one of await all()) await api(`/v1/orchestrators/${one.id}`, { method: "DELETE" });
  await signIn(page);
  await expect(page.getByTestId("destination-picker")).toHaveCount(0); // nothing to choose between
  await nav(page, info).locator('[data-place="orchestrators"], button:has-text("Orchestrators")').first().click();
  await expect(page.getByTestId("orchestrators-empty")).toContainText("one standing conversation about a project");
  await shot(page, info, "empty");
  await page.getByTestId("first-orchestrator").click();
  const dialog = page.getByTestId("new-orchestrator-dialog");
  await expect(dialog.getByTestId("orchestrator-name")).toBeFocused();
  await expect(dialog.getByTestId("orchestrator-session-model")).toHaveText("Auto");
  // its own model is a real one from the start, and the list has no Auto
  await expect(dialog.getByTestId("orchestrator-model")).toHaveText(/\w/);
  await expect(dialog.getByTestId("orchestrator-model")).not.toHaveText(/auto|default/i);
  await dialog.getByTestId("orchestrator-model").click();
  await expect(page.getByTestId("session-model-auto")).toHaveCount(0);
  await dialog.getByTestId("orchestrator-model").click();
  await dialog.getByTestId("orchestrator-name").fill("House");
  await dialog.getByTestId("orchestrator-instructions").fill("The house and its servers. Never delete a photo.");
  await dialog.getByTestId("orchestrator-folder").fill(join(FOLDER, "nowhere"));
  await dialog.getByTestId("orchestrator-create").click();
  await expect(dialog.getByTestId("orchestrator-problem")).toBeVisible(); // no such folder
  await dialog.getByTestId("orchestrator-folder").fill(FOLDER);
  await shot(page, info, "new");
  await dialog.getByTestId("orchestrator-create").click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByTestId("chat-title")).toHaveText("House");
  const house = await byName("House");
  expect(house).toMatchObject({ instructions: "The house and its servers. Never delete a photo.", folder: FOLDER, session_model: null });
  expect((house as { model?: string }).model).toBeTruthy();
  expect(await page.evaluate(() => window.location.hash)).toBe(`#/orchestrators/${house.id}`);

  // the second, from the list; its name must be its own
  await list(page, info);
  await page.getByTestId("new-orchestrator").click();
  await dialog.getByTestId("orchestrator-name").fill("House");
  await dialog.getByTestId("orchestrator-create").click();
  await expect(dialog.getByTestId("orchestrator-problem")).toBeVisible();
  await dialog.getByTestId("orchestrator-name").fill("Garden, terrace and greenhouse");
  await dialog.getByTestId("orchestrator-create").click();
  await expect(page.getByTestId("chat-title")).toHaveText("Garden, terrace and greenhouse");
  await list(page, info);
  await expect(page.getByTestId("orchestrator-row")).toHaveCount(2);
});

test("each has its own sessions, and only those", async ({ page }, info) => {
  const [house, garden] = [await byName("House"), await byName("Garden")].map((one) => one ?? null);
  const second = garden ?? (await byName("Garden, terrace and greenhouse"));
  await signIn(page);
  await at(page, `#/orchestrators/${house.id}`);
  await expect(page.getByTestId("chat-title")).toHaveText("House");
  await say(page, "Get the house in order, please");
  await expect(page.getByTestId("made-cards").first().getByTestId("made-card")).toHaveCount(4);
  await list(page, info);
  await rowOf(page, "Garden").locator(".srow").click();
  await expect(page.getByTestId("chat-title")).toHaveText("Garden, terrace and greenhouse");
  await expect(page.getByTestId("made-card")).toHaveCount(0);
  await say(page, "Plan the beds for spring");
  await expect(page.locator('[data-testid="made-card"][data-act="done"]')).toContainText("Done. Peas and spinach first, in March.");
  await panel(page, info);
  await expect(page.getByTestId("made-row")).toHaveCount(1);
  await expect(group(page, "idle")).toContainText("Plan the garden beds");
  await expect(page.getByTestId("made-artifact")).toContainText("What to sow, by month");
  await shot(page, info, "garden");
  await page.getByTestId("made-artifact").click();
  await expect(page.getByTestId("artifact-panel")).toContainText("Peas and spinach");
  await shot(page, info, "artifact");

  await at(page, `#/orchestrators/${house.id}`);
  await expect(page.getByTestId("chat-title")).toHaveText("House");
  await panel(page, info);
  await expect(page.getByTestId("made-row")).toHaveCount(4);
  await expect(page.getByTestId("made-artifact")).toHaveCount(0);
  await expect(group(page, "working")).toContainText("Rename the invoices");
  await expect(group(page, "waiting").filter({ hasText: "Upgrade the database" })).toContainText("pg-switch --to 17");
  // one that failed waits on him too, until he has seen it, and says what went wrong
  const failed = group(page, "waiting").filter({ hasText: "Sort the photos" });
  await expect(failed.getByLabel("ended with an error")).toBeVisible();
  await expect(failed).not.toContainText("No answer");
  await expect(group(page, "idle")).toContainText("Works again. The disk was renamed");
  await shot(page, info, "panel");
  await shutPanel(page, info);
  await expect(page.getByTestId("gary-state")).toContainText("2 sessions wait on you, 1 working");
  await shot(page, info, "house");
  await list(page, info);
  await expect(rowOf(page, "House").getByTestId("orchestrator-waits")).toHaveAttribute("aria-label", "2 sessions wait on you");
  await expect(rowOf(page, "Garden").getByTestId("orchestrator-waits")).toHaveCount(0);
  if (!phone(info)) await expect(page.getByTestId("rail").getByTestId("gary-waits")).toHaveText("2");
  await shot(page, info, "list");

  // each kept its own on the daemon too
  const titles = async (id: string) => {
    const p = await api(`/v1/orchestrators/${id}/sessions`);
    return [...p.waiting, ...p.working, ...p.idle, ...p.resolved].map((s: any) => s.title).sort();
  };
  expect(await titles(house.id)).toEqual(["Fix the nightly backup", "Rename the invoices", "Sort the photos", "Upgrade the database"]);
  expect(await titles(second.id)).toEqual(["Plan the garden beds"]);
});

test("a session opens beside the list and the panel, with a way back", async ({ page }, info) => {
  const house = await byName("House");
  await signIn(page);
  await at(page, `#/orchestrators/${house.id}`);
  await panel(page, info);
  await group(page, "waiting").filter({ hasText: "Upgrade the database" }).click();
  await expect(page.getByTestId("chat-title")).toHaveText("Upgrade the database");
  await expect(page.getByRole("button", { name: "Approve" }).first()).toBeVisible();
  await expect(page.getByTestId("made-strip")).toContainText("House made this session. What you write goes straight to Percival.");
  await expect(page.getByTestId("message-from").first()).toHaveText(/from House/);
  if (!phone(info)) {
    await expect(page.getByTestId("orchestrator-pane")).toBeVisible();
    await expect(page.getByTestId("made-panel").locator('[aria-current="true"]')).toContainText("Upgrade the database");
  }
  await shot(page, info, "session");
  await page.getByTestId("back-to-gary").click();
  await expect(page.getByTestId("gary-head")).toBeVisible();
  expect(await page.evaluate(() => window.location.hash)).toBe(`#/orchestrators/${house.id}`);
});

test("the list of chats has none of them; a search finds them and says whose they are", async ({ page }, info) => {
  const own = await post("/v1/sessions", { cwd: "" });
  await fetch(`${URL}/v1/sessions/${own.id}/turns`, {
    method: "POST",
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
    body: JSON.stringify({ text: "Hello" }),
  }).then((answer) => answer.text());
  await post(`/v1/sessions/${own.id}/title`, { title: "My own chat about the database" });
  await signIn(page);
  const home = await page.getByTestId("sessions-table").innerText();
  for (const title of ["House", "Garden", "Upgrade the database", "Fix the nightly backup"]) expect(home).not.toContain(title);
  await at(page, `#/chat/${own.id}`);
  const pane = await list(page, info, "session-pane");
  await expect(pane.getByTestId("session-row").first()).toBeVisible();
  await expect(pane.locator('[data-group="Gary"], [data-owner], [data-made], [data-orchestrator]')).toHaveCount(0);
  await expect(pane).not.toContainText("Upgrade the database");
  await pane.getByLabel("Search sessions").fill("Upgrade the database");
  const hit = pane.getByTestId("session-row").filter({ hasText: "Upgrade the database" });
  await expect(hit.getByTestId("session-orchestrator")).toHaveText("House");
  await shot(page, info, "search");
  await hit.locator(".srow").click();
  await expect(page.getByTestId("made-strip")).toBeVisible();
  const { id } = await byName("House");
  expect(await page.evaluate(() => window.location.hash)).toMatch(new RegExp(`^#/orchestrators/${id}/`));
});

test("settings are kept, over a reload too, and say who they reach", async ({ page }, info) => {
  const { id } = await byName("House");
  await signIn(page);
  await at(page, `#/orchestrators/${id}`);
  await page.getByTestId("orchestrator-gear").click();
  const dialog = page.getByTestId("orchestrator-settings");
  await expect(dialog.getByTestId("new-sessions-only")).toContainText("reaches new sessions, not those that exist");
  await expect(dialog.getByTestId("orchestrator-session-model")).toHaveText("Auto");
  await shot(page, info, "settings");
  await dialog.getByTestId("orchestrator-instructions").fill("Ask before anything is deleted.");
  await dialog.getByTestId("orchestrator-folder").click();
  await expect(dialog.getByTestId("orchestrator-saved")).toBeVisible();
  await dialog.getByTestId("orchestrator-session-model").click();
  await expect(page.getByTestId("session-model-auto")).toContainText("current"); // first in the list
  await page.locator(".pop.floating").getByRole("button", { name: /compact-test/ }).click();
  await expect(dialog.getByTestId("orchestrator-session-model")).toHaveText(/compact/i);
  await dialog.getByTestId("orchestrator-session-effort").click();
  await page.locator(".pop.floating").getByRole("button", { name: "low" }).click();
  await expect(dialog.getByTestId("orchestrator-session-effort")).toHaveText("low");
  await dialog.getByTestId("orchestrator-name").fill("House and home");
  await page.keyboard.press("Escape"); // leaving saves the name as well
  await expect(dialog).toHaveCount(0);
  await expect(page.getByTestId("chat-title")).toHaveText("House and home");
  await page.reload();
  await page.getByTestId("orchestrator-gear").click();
  await expect(dialog.getByTestId("orchestrator-name")).toHaveValue("House and home");
  await expect(dialog.getByTestId("orchestrator-instructions")).toHaveValue("Ask before anything is deleted.");
  await expect(dialog.getByTestId("orchestrator-folder")).toHaveValue(FOLDER);
  await expect(dialog.getByTestId("orchestrator-session-effort")).toHaveText("low");
  expect(await byName("House and home")).toMatchObject({ session_model: "lokal/compact-test", session_effort: "low" });
  // back to Auto
  await dialog.getByTestId("orchestrator-session-model").click();
  await page.getByTestId("session-model-auto").click();
  await expect(dialog.getByTestId("orchestrator-session-model")).toHaveText("Auto");
  await expect.poll(async () => (await byName("House and home")).session_model).toBeNull();
  await page.keyboard.press("Escape");

  // and the name from the row's menu
  await list(page, info);
  await rowOf(page, "House and home").getByTestId("orchestrator-more").click();
  await page.getByTestId("orchestrator-rename-start").click();
  await page.getByTestId("orchestrator-rename-input").fill("House");
  await page.keyboard.press("Enter");
  await expect.poll(async () => (await byName("House"))?.id).toBe(id);
});

test("a session is resolved and reopened from its menu", async ({ page }, info) => {
  const { id } = await byName("House");
  await signIn(page);
  await at(page, `#/orchestrators/${id}`);
  await panel(page, info);
  const menuOf = async (title: string) => {
    const row = page.locator(".gsrow-w").filter({ hasText: title });
    await row.hover();
    await row.getByTestId("made-more-menu").click();
  };
  await menuOf("Fix the nightly backup");
  await page.getByTestId("made-resolve").click();
  await expect(page.getByTestId("made-resolved")).toContainText("1");
  await expect(group(page, "idle").filter({ hasText: "Fix the nightly backup" })).toHaveCount(0);
  await expect(group(page, "resolved")).toHaveCount(0); // folded away
  await page.getByTestId("made-resolved").click();
  await expect(group(page, "resolved")).toContainText("You resolved it");
  await shot(page, info, "resolved");
  await menuOf("Fix the nightly backup");
  await expect(page.getByTestId("made-resolve")).toHaveText("Reopen");
  await page.getByTestId("made-resolve").click();
  await expect(group(page, "idle").filter({ hasText: "Fix the nightly backup" })).toHaveCount(1);
  // the failed one is seen: it no longer waits
  await group(page, "waiting").filter({ hasText: "Sort the photos" }).click();
  await expect(page.getByTestId("chat-title")).toHaveText("Sort the photos");
  await panel(page, info);
  await expect(group(page, "idle").filter({ hasText: "Sort the photos" })).toHaveCount(1);
});

test("Home sends where it was told last", async ({ page }, info) => {
  const garden = await byName("Garden, terrace and greenhouse");
  await signIn(page);
  const pick = page.getByTestId("destination-picker");
  await expect(pick).toHaveText("New chat");
  await pick.click();
  await expect(page.getByTestId("destination")).toHaveCount(3);
  await shot(page, info, "home-choice");
  await page.locator(`[data-testid="destination"][data-to="${garden.id}"]`).click();
  await expect(pick).toHaveText("Garden, terrace and greenhouse");
  await page.reload();
  await expect(pick).toHaveText("Garden, terrace and greenhouse");
  await shot(page, info, "home");
  await page.locator('[data-part~="composer-input"], [data-testid="rich-input"]').first().fill("Water the lawn on Fridays");
  await page.getByTestId("home-send").click();
  await expect(page.getByTestId("chat-title")).toHaveText("Garden, terrace and greenhouse");
  await expect(page.locator(".m.gary").last()).toContainText("watered on Fridays");
  // and back to a new chat
  await at(page, "#/");
  await pick.click();
  await page.locator('[data-testid="destination"][data-to="new"]').click();
  await page.locator('[data-part~="composer-input"], [data-testid="rich-input"]').first().fill("Something else");
  await page.getByTestId("home-send").click();
  await expect(page.locator(".m.gary").last()).toContainText("Noted.");
  expect(await page.evaluate(() => window.location.hash)).toMatch(/^#\/chat\//);
});

test("Check server, Talk with Gary and the shortcut on Home go where Home sends", async ({ page }) => {
  const garden = await byName("Garden, terrace and greenhouse");
  const there = `#/orchestrators/${garden.id}`;
  const hash = () => page.evaluate(() => window.location.hash);
  const soft = expect.configure({ soft: true });
  await signIn(page);
  await page.getByTestId("destination-picker").click();
  await page.locator(`[data-testid="destination"][data-to="${garden.id}"]`).click();

  await page.keyboard.press("Control+k");
  await page.getByRole("textbox", { name: "Go to" }).fill("Talk with Gary");
  // a click, not Enter: the pointer left over from the picker can mark another row
  await page.getByTestId("palette").getByRole("button", { name: /Talk with Gary/ }).click();
  await soft.poll(hash).toBe(there);

  await at(page, "#/");
  await expect(page.getByTestId("home-voice")).toBeVisible();
  await page.keyboard.press("Control+Shift+Space");
  await soft.poll(hash).toBe(there);

  await at(page, "#/");
  await page.getByText("Check server").click();
  await soft(page.getByTestId("chat-title")).toHaveText("Garden, terrace and greenhouse");
  await soft(page.locator(".m.gary").last()).toContainText("Plenty of RAM and disk.");
});

test("a message from Home waits for the turn that runs there", async ({ page }) => {
  const garden = await byName("Garden, terrace and greenhouse");
  const hold = (on: boolean) => fetch(`${MODEL}/_fake`, { method: "POST", body: JSON.stringify({ turn_hold: on }) });
  await signIn(page);
  await page.getByTestId("destination-picker").click();
  await page.locator(`[data-testid="destination"][data-to="${garden.id}"]`).click();
  await hold(true);
  try {
    void fetch(`${URL}/v1/sessions/${garden.id}/turns`, {
      method: "POST",
      headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
      body: JSON.stringify({ text: "Anything new?" }),
    }).then((answer) => answer.text());
    await expect.poll(async () => (await byName("Garden, terrace and greenhouse")).running).toBe(true);
    await page.locator('[data-part~="composer-input"], [data-testid="rich-input"]').first().fill("Water the lawn, this time on Mondays");
    await page.getByTestId("home-send").click();
    await expect(page.getByTestId("message-waits")).toContainText("this time on Mondays");
  } finally {
    await hold(false);
  }
  await expect(page.getByTestId("user-message").last()).toContainText("this time on Mondays");
  await expect(page.getByTestId("message-waits")).toHaveCount(0);
  await expect.poll(async () => (await byName("Garden, terrace and greenhouse")).running).toBe(false);
});

test("a job delivers to the one it was told to", async ({ page }) => {
  const house = await byName("House");
  for (const job of (await api("/v1/jobs")).jobs) await api(`/v1/jobs/${job.id}`, { method: "DELETE" });
  await signIn(page);
  await at(page, "#/jobs");
  await page.getByTestId("new-job").click();
  await page.locator("#job-name").fill("Backup check");
  await page.locator("#job-prompt").fill("job says: disk 2 is missing");
  await expect(page.getByTestId("job-to-select").locator('option[value^="main:"]')).toHaveCount(2);
  await page.getByTestId("job-to-select").selectOption({ label: "House" });
  await page.getByTestId("save-job").click();
  await expect(page.getByTestId("job-card")).toContainText("House");
  const [job] = (await api("/v1/jobs")).jobs;
  expect(job).toMatchObject({ deliver: "main", deliver_to: { id: house.id, name: "House" } });
  await post(`/v1/jobs/${job.id}/run`);
  await at(page, `#/orchestrators/${house.id}`);
  await expect(page.getByTestId("process-note").filter({ hasText: 'The job "Backup check"' })).toHaveCount(1);
  await expect(page.locator(".m.gary").last()).toContainText("Disk 2 is missing from the backup.");
  // what the job found reached it as data, and its answer is to that note
  const { messages } = await api(`/v1/sessions/${house.id}?messages=1`);
  const words = (message: any) => message.content.map((part: any) => part.text ?? "").join("");
  const note = messages.findIndex((m: any) => m.role === "user" && words(m).includes('The job "Backup check"'));
  expect(words(messages[note])).toMatch(/<untrusted_data[^]*disk 2 is missing[^]*<\/untrusted_data>/);
  expect(messages[note + 1].role).toBe("assistant");
  expect(words(messages[note + 1])).toBe("Disk 2 is missing from the backup.");
  const [run] = (await api(`/v1/jobs/${job.id}/runs`)).runs;
  expect(run).toMatchObject({ status: "ok", delivered: true, note: "" });
});

test("a job sends its answer to a session, only if there is something", async ({ page }, info) => {
  for (const job of (await api("/v1/jobs")).jobs) await api(`/v1/jobs/${job.id}`, { method: "DELETE" });
  const { id } = await post("/v1/sessions");
  await post(`/v1/sessions/${id}/title`, { title: "The tunnel" });
  const turn = await fetch(`${URL}/v1/sessions/${id}/turns`, {
    method: "POST",
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
    body: JSON.stringify({ text: "Fix the tunnel" }),
  });
  await turn.text(); // its events, to the end
  await expect.poll(async () => (await api(`/v1/sessions/${id}`)).running).toBe(false);
  await signIn(page);
  await at(page, "#/jobs");
  await page.getByTestId("new-job").click();
  await page.locator("#job-name").fill("Watch the router");
  await page.locator("#job-prompt").fill("Is the router up?");
  await page.locator("#job-only-if").fill("the router answers again");
  await page.getByTestId("job-to-select").selectOption({ label: "The tunnel" });
  await page.getByTestId("job-to-select").scrollIntoViewIfNeeded();
  await shot(page, info, "job-to-session");
  await page.getByTestId("save-job").click();
  await expect(page.getByTestId("job-card")).toContainText("The tunnel");
  await expect(page.getByTestId("job-only-if")).toHaveText("the router answers again");
  await expect(page.getByTestId("job-to")).toHaveText("to The tunnel");
  const [job] = (await api("/v1/jobs")).jobs;
  expect(job).toMatchObject({ deliver: "session", deliver_to: { id, name: "The tunnel", gone: false } });
  await post(`/v1/jobs/${job.id}/run`);
  await at(page, `#/chat/${id}`);
  await expect(page.getByTestId("process-note").filter({ hasText: 'The job "Watch the router"' })).toHaveCount(1);
  await expect(page.locator(".m.gary").last()).toContainText("The router is back.");
  await shot(page, info, "job-in-session");
  await api(`/v1/sessions/${id}`, { method: "DELETE" });
  await at(page, "#/jobs");
  await expect(page.getByTestId("job-to")).toHaveText("to The tunnel (deleted)");
  await expect(page.getByTestId("job-card")).toContainText('the Inbox, since the session "The tunnel" was deleted');
  await shot(page, info, "job-session-deleted");
  await post(`/v1/jobs/${job.id}/run`);
  await expect.poll(async () => (await api(`/v1/jobs/${job.id}/runs`)).runs[0].note).toContain("went to the Inbox");
  await api(`/v1/jobs/${job.id}`, { method: "DELETE" });
});

test("old links go to the right place", async ({ page }) => {
  const house = await byName("House");
  const made = (await api(`/v1/orchestrators/${house.id}/sessions`)).idle[0];
  await signIn(page);
  for (const [from, to] of [
    [`#/gary/${made.id}`, `#/orchestrators/${house.id}/${made.id}`],
    [`#/gary/${house.id}`, `#/orchestrators/${house.id}`],
    [`#/chat/${made.id}`, `#/orchestrators/${house.id}/${made.id}`],
    [`#/chat/${house.id}`, `#/orchestrators/${house.id}`],
    ["#/gary", `#/orchestrators/${house.id}`], // the one opened last
  ]) {
    await at(page, "#/jobs");
    await at(page, from);
    await expect.poll(() => page.evaluate(() => window.location.hash), { message: from }).toBe(to);
  }
});

test("archived it is out of the way and can be brought back; deleted it is gone with its sessions", async ({ page }, info) => {
  const garden = await byName("Garden, terrace and greenhouse");
  await signIn(page);
  await at(page, `#/orchestrators/${garden.id}`);
  await list(page, info);
  await rowOf(page, "Garden").getByTestId("orchestrator-more").click();
  await shot(page, info, "menu");
  await page.getByTestId("orchestrator-archive").click();
  await expect.poll(async () => (await byName("Garden, terrace and greenhouse")).archived).toBe(true);
  await expect(page.locator('[data-testid="orchestrator-row"]').filter({ hasText: "Garden" })).toHaveCount(0);
  await shutList(page, info);
  await expect(page.getByTestId("archived-strip")).toBeVisible();
  await shot(page, info, "archived");
  await page.getByTestId("bring-back").click();
  await expect(page.getByTestId("archived-strip")).toHaveCount(0);
  await list(page, info);
  await expect(rowOf(page, "Garden")).toHaveCount(1);
  if (phone(info)) {
    // the one on screen already: its list shuts all the same
    await rowOf(page, "Garden").locator(".srow").click();
    await expect(page.locator(".panes-open")).toHaveCount(0);
    await list(page, info);
  }

  await rowOf(page, "Garden").getByTestId("orchestrator-more").click();
  await page.getByTestId("orchestrator-delete").click();
  const ask = page.getByTestId("delete-orchestrator");
  await expect(ask).toContainText("its one session go");
  await shot(page, info, "delete");
  await ask.getByTestId("delete-orchestrator-confirm").click();
  await expect(ask).toHaveCount(0);
  await expect.poll(async () => (await all()).map((one) => one.name)).toEqual(["House"]);
  await expect(page.getByTestId("chat-title")).toHaveText("House"); // the one that is left
  expect((await api("/v1/sessions?q=Plan%20the%20garden%20beds")).sessions).toEqual([]);
});

test("off in Settings there is no place for them, and Home starts a new chat", async ({ page }, info) => {
  await signIn(page);
  await api("/v1/config", { method: "PATCH", body: JSON.stringify({ orchestrator: { enabled: false } }) });
  try {
    await page.reload();
    await expect(page.getByTestId("sessions-table")).toBeVisible();
    await expect(page.getByTestId("destination-picker")).toHaveCount(0);
    await expect(nav(page, info)).not.toContainText("Orchestrators");
    await at(page, "#/orchestrators");
    await expect(page.getByTestId("orchestrators-off")).toContainText("Settings");
  } finally {
    await api("/v1/config", { method: "PATCH", body: JSON.stringify({ orchestrator: { enabled: true } }) });
  }
});
