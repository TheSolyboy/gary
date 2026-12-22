/**
 * The marks in the chat lists (docs/design/orchestrator.md, API 39) and, on a Gary with one
 * orchestrator (API 38 and 39; from API 40 see e2e/orchestrators.spec.ts), Gary's own page in
 * the web UI against a real daemon and a fake model (no real model call): a chat that finishes
 * while another is open is green in the list until it is opened, also after a reload; one that
 * failed is red; one that ends in a window behind another waits until that window is in front; the
 * sessions Gary made are a group of their own; his page has their cards, the panel by state, and
 * keeps the panel when one of them is opened. Desktop at 1440 px and a 390 px phone with touch.
 *
 *   python -m tests.fake_compaction_model --port 7772
 *   GARY_HOME=<throwaway> gary serve --port 7771
 *       # its config: as for e2e/orchestrator.spec.ts on these ports, and two agents:
 *       # [agents.percival] name = "Percival", [agents.merlin] name = "Merlin", and a rule that
 *       # makes a program that does not exist wait for approval (nothing real is ever run):
 *       # [[approval.rules]] pattern = 'pg-switch', reason = "Restarts the database."
 *   GARY_E2E_GARY_HOME=<that home> npm run e2e:gary
 *
 *   GARY_E2E_GARY_URL / _MODEL   the daemon and the fake model
 *   GARY_E2E_SHOTS               where the PNGs go, named with GARY_E2E_THEME_NAME ("dark")
 */

import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const URL = (process.env.GARY_E2E_GARY_URL ?? "http://127.0.0.1:7771").replace(/\/$/, "");
const MODEL = (process.env.GARY_E2E_GARY_MODEL ?? "http://127.0.0.1:7772").replace(/\/$/, "");
const HOME = process.env.GARY_E2E_GARY_HOME;
const TOKEN = HOME && existsSync(join(HOME, "serve.token")) ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots", "gary");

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
/** Another device sends a message and does not stay to read the answer. */
const say = async (id: string, text: string) => {
  const response = await fetch(`${URL}/v1/sessions/${id}/turns`, {
    method: "POST",
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  if (!response.ok) throw new Error(`turn: ${response.status} ${await response.text()}`);
  void response.text().catch(() => undefined);
};
const rules = (list: Record<string, unknown>[]) =>
  fetch(`${MODEL}/_fake`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rules: list, hold: false, turn_hold: false, context: 2_000 }),
  });

const begin = (title: string, agent: string, message: string) => ({
  name: "sessions",
  arguments: { action: "start", title, agent, message },
});
const RULES = [
  // what comes back to Gary: the note names the sessions, so it goes first
  { when: "[Gary note] Your sessions reported", says: "The database and the trip wait for you. The rest is in hand." },
  { when: "What is the weather", says: "Clear and cold, 3 degrees.", seconds: 1 },
  { when: "Say it slowly", says: "There you are.", seconds: 60 },
  { when: "Break it", error: true, says: "" },
  {
    when: "Get the house in order",
    first: "I'll split that into five and keep an eye on them.",
    calls: [
      begin("Fix the nightly backup", "percival", "The nightly backup failed. Find out why and fix it."),
      begin("Upgrade the database", "percival", "Upgrade PostgreSQL from 16 to 17. Take a full dump first."),
      begin("Plan the Lisbon trip", "merlin", "Find flights and two hotels for a weekend in Lisbon in March."),
      begin("Rename the invoices", "gary", "Rename the scanned invoices to date, sender and amount."),
      begin("Sort the photos", "merlin", "Sort the holiday photos by place."),
    ],
    says: "They are at work. I'll tell you when something needs you.",
  },
  {
    when: "The nightly backup failed",
    says: "**Works again.** The disk was renamed, so it copied to a place that was gone. The full run went through: 14 folders in 6 minutes.",
    seconds: 1,
  },
  {
    when: "Upgrade PostgreSQL",
    first: "The dump is good: 1.8 GB, and it opens. Only the switch is left. It needs a restart.",
    calls: [{ name: "terminal", arguments: { command: "pg-switch --to 17" } }],
    says: "Restarted.",
  },
  {
    when: "Find flights",
    calls: [{ name: "clarify", arguments: { question: "Fly out Thursday evening or Friday?", choices: ["Thursday", "Friday"] } }],
    says: "Thursday it is.",
  },
  { when: "Rename the scanned invoices", says: "All 48 are renamed.", seconds: 600 },
  { when: "Sort the holiday photos", error: true, says: "" },
  { when: "Keep the last 14 days", says: "Done, it keeps 14 days now. The disk has room for about 40.", seconds: 1 },
];

test.beforeAll(async () => {
  expect((await api("/v1/health")).api).toBeGreaterThanOrEqual(39);
  await rules(RULES);
  for (const s of (await api("/v1/sessions?limit=100")).sessions) {
    await post(`/v1/sessions/${s.id}/interrupt`);
    await api(`/v1/sessions/${s.id}`, { method: "DELETE" }).catch(() => undefined);
  }
});

/** The one page is what an app shows of a Gary with one orchestrator. */
async function onePage() {
  const { api: level } = await api("/v1/health");
  test.skip(level >= 40, "this Gary has several orchestrators: e2e/orchestrators.spec.ts");
}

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
const rowOf = (page: Page, title: string) => page.getByTestId("session-pane").getByTestId("session-row").filter({ hasText: title });
const mark = (page: Page, title: string) => rowOf(page, title).getByTestId("chat-mark");

async function chat(title: string, first?: string): Promise<string> {
  const made = await post("/v1/sessions", { cwd: "" });
  await say(made.id, first ?? "Hello");
  await expect.poll(async () => (await api(`/v1/sessions/${made.id}`)).running).toBe(false);
  await post(`/v1/sessions/${made.id}/title`, { title });
  await post(`/v1/sessions/${made.id}/seen`);
  return made.id;
}

async function shot(page: Page, info: TestInfo, name: string) {
  await page.waitForTimeout(900);
  const theme = process.env.GARY_E2E_THEME_NAME ?? "dark";
  await page.screenshot({ path: join(SHOTS, `${info.project.name}-${theme}-${name}.png`) });
}

test("a chat that finishes while another is open is green until it is opened", async ({ page }, info) => {
  const open = await chat("Shopping list");
  const other = await chat("Weather in Oslo");
  const broken = await chat("Print the labels");
  await signIn(page);
  await at(page, `#/chat/${open}`);
  await list(page, info);
  // seen: no mark says otherwise
  await expect(rowOf(page, "Weather in Oslo")).toHaveCount(1);
  await expect(mark(page, "Weather in Oslo")).not.toHaveAttribute("data-mark", /./);

  await say(other, "What is the weather like?");
  await say(broken, "Break it");
  await expect(mark(page, "Weather in Oslo")).toHaveAttribute("data-mark", "new");
  await expect(mark(page, "Weather in Oslo")).toHaveAttribute("aria-label", "finished, not seen yet");
  await expect(mark(page, "Print the labels")).toHaveAttribute("data-mark", "error");
  await expect(mark(page, "Print the labels")).toHaveAttribute("aria-label", "ended with an error, not seen yet");
  await expect(rowOf(page, "Weather in Oslo").locator(".srow span").last()).toHaveCSS("font-weight", "600");
  await shot(page, info, "marks");

  await rowOf(page, "Weather in Oslo").locator(".srow").click();
  await expect(page.getByTestId("chat-title")).toHaveText("Weather in Oslo");
  await expect.poll(async () => (await api(`/v1/sessions/${other}`)).unread).toBe(false);
  await list(page, info);
  await expect(mark(page, "Weather in Oslo")).not.toHaveAttribute("data-mark", /./);
  await expect(mark(page, "Print the labels")).toHaveAttribute("data-mark", "error"); // not opened
  await page.reload();
  await list(page, info);
  await expect(mark(page, "Print the labels")).toHaveAttribute("data-mark", "error");
  await expect(mark(page, "Weather in Oslo")).not.toHaveAttribute("data-mark", /./);
  // seen on another device: gone here too, at the next look at the list
  await post(`/v1/sessions/${broken}/seen`);
  await expect(mark(page, "Print the labels")).not.toHaveAttribute("data-mark", /./, { timeout: 25_000 });
});

test("a chat open in a window behind another is not seen until the window is in front", async ({ page }, info) => {
  const id = await chat("Behind the browser");
  await signIn(page);
  await at(page, `#/chat/${id}`);
  await expect(page.getByTestId("chat-title")).toHaveText("Behind the browser");
  const front = (focus: boolean) =>
    page.evaluate((has) => {
      document.hasFocus = () => has;
      window.dispatchEvent(new Event(has ? "focus" : "blur"));
    }, focus);
  await front(false);
  await say(id, "What is the weather like?");
  await expect(page.locator(".m.gary").last()).toContainText("Clear and cold");
  await expect.poll(async () => (await api(`/v1/sessions/${id}`)).unread).toBe(true);
  await page.waitForTimeout(1500);
  expect((await api(`/v1/sessions/${id}`)).unread).toBe(true);
  await list(page, info);
  await expect(mark(page, "Behind the browser")).toHaveAttribute("data-mark", "new");
  await front(true);
  await expect.poll(async () => (await api(`/v1/sessions/${id}`)).unread).toBe(false);
  await expect(mark(page, "Behind the browser")).not.toHaveAttribute("data-mark", /./);
  // and one that ends in front of him never is
  await say(id, "What is the weather like?");
  await expect(page.locator(".m.gary")).toHaveCount(3);
  await expect.poll(async () => (await api(`/v1/sessions/${id}`)).running).toBe(false);
  await expect.poll(async () => (await api(`/v1/sessions/${id}`)).unread).toBe(false);
});

test("a turn he stops is not something to see", async ({ page }, info) => {
  const id = await chat("Stop this one");
  const open = await chat("Another chat");
  await signIn(page);
  await at(page, `#/chat/${open}`);
  await list(page, info);
  await say(id, "Say it slowly");
  await expect(mark(page, "Stop this one")).toHaveAttribute("data-mark", "run");
  await post(`/v1/sessions/${id}/interrupt`);
  await expect(mark(page, "Stop this one")).not.toHaveAttribute("data-mark", /./);
  expect((await api(`/v1/sessions/${id}`)).unread).toBe(false);
});

test("Gary's own page: the cards, the panel by state, and a session opened beside it", async ({ page }, info) => {
  await onePage();
  const phone = info.project.name === "phone";
  await signIn(page);
  await (phone ? page.getByTestId("tabbar") : page.getByTestId("rail")).getByRole("button", { name: /^Gary/ }).last().click();
  await expect(page.getByTestId("gary-head").getByRole("heading")).toHaveText("Gary");
  await expect(page.getByTestId("session-pane")).toHaveCount(0);
  await page.locator('[data-part~="composer-input"], [data-testid="rich-input"]').first().fill("Get the house in order, please");
  await page.getByTestId("send").click();

  // what he sent: one panel, a card for each
  const cards = page.getByTestId("made-cards");
  await expect(cards.first().getByTestId("made-card")).toHaveCount(5);
  await expect(cards.first()).toContainText("Fix the nightly backup");
  await expect(cards.first()).toContainText("Percival");
  // what came back: the answer as one line, and those that wait
  const backup = page.locator('[data-testid="made-card"][data-act="done"]');
  await expect(backup.first()).toContainText("Works again. The disk was renamed");
  await expect(page.locator('[data-testid="made-card"][data-act="waits"]')).toHaveCount(2);
  await expect(page.getByTestId("process-note")).toHaveCount(0);
  await expect(page.getByTestId("gary-state")).toContainText("2 sessions wait on you, 1 working");

  if (phone) await page.getByTestId("made-toggle").click();
  const panel = page.getByTestId("made-panel");
  const group = (state: string) => panel.locator(`[data-state="${state}"]`).getByTestId("made-row");
  await expect(group("waiting")).toHaveCount(2);
  await expect(group("working")).toHaveCount(1);
  await expect(group("idle")).toHaveCount(2);
  await expect(group("waiting").filter({ hasText: "Upgrade the database" })).toContainText("pg-switch --to 17");
  await expect(group("idle").filter({ hasText: "Fix the nightly backup" }).getByTestId("chat-mark")).toHaveAttribute("data-mark", "new");
  await expect(group("idle").filter({ hasText: "Sort the photos" }).getByTestId("chat-mark")).toHaveAttribute("data-mark", "error");
  if (phone) await shot(page, info, "gary-panel");
  if (phone) await page.getByTestId("made-close").click();
  await shot(page, info, "gary");

  // the same cards after a reload
  await expect.poll(async () => (await api("/v1/sessions?limit=1")).sessions[0].running).toBe(false);
  await expect(page.getByTestId("send")).toBeVisible();
  const drawn = await page.getByTestId("made-card").allInnerTexts();
  await page.reload();
  await expect(page.getByTestId("made-card").first()).toBeVisible();
  expect(await page.getByTestId("made-card").allInnerTexts()).toEqual(drawn);
  await expect(backup.first()).toContainText("Works again. The disk was renamed");

  // open one from the page: his sessions stay beside it
  if (phone) await page.getByTestId("made-toggle").click();
  await group("idle").filter({ hasText: "Fix the nightly backup" }).click();
  await expect(page.getByTestId("chat-title")).toHaveText("Fix the nightly backup");
  await expect(page.getByTestId("made-strip")).toContainText("Gary made this session. What you write goes straight to Percival.");
  await expect(page.getByTestId("message-from").first()).toHaveText(/from Gary/);
  await page.locator('[data-part~="composer-input"], [data-testid="rich-input"]').first().fill("Keep the last 14 days instead of 7");
  await page.getByTestId("send").click();
  await expect(page.locator(".m.gary").last()).toContainText("it keeps 14 days now");
  await expect(page.getByTestId("message-from").last()).toHaveText("You");
  if (!phone) {
    const row = group("idle").filter({ hasText: "Fix the nightly backup" });
    await expect(row).toHaveAttribute("aria-current", "true");
    await expect(row.getByTestId("chat-mark")).toHaveCount(0); // open here: seen
  }
  await shot(page, info, "session");

  // one that waits on him
  if (phone) await page.getByTestId("made-toggle").click();
  await group("waiting").filter({ hasText: "Upgrade the database" }).click();
  await expect(page.getByTestId("chat-title")).toHaveText("Upgrade the database");
  await expect(page.getByRole("button", { name: "Approve" }).first()).toBeVisible();
  await shot(page, info, "waits");
  await page.getByTestId("back-to-gary").click();
  await expect(page.getByTestId("gary-head")).toBeVisible();
});

test("the sessions he made are a group of their own in the chat list", async ({ page }, info) => {
  await onePage();
  const open = await chat("My own chat");
  const made = (await api("/v1/sessions?limit=100")).sessions.filter((s: any) => s.made_by === "orchestrator");
  await signIn(page);
  // the rail says how many wait on him
  if (info.project.name === "desktop") await expect(page.getByTestId("rail").getByTestId("gary-waits")).toHaveText("2");
  await at(page, `#/chat/${open}`);
  const pane = await list(page, info);
  const group = pane.locator('[data-testid="session-group"][data-group="Gary"]');
  await expect(group.getByTestId("session-row")).toHaveCount(made.length);
  await expect(pane.locator('[data-made="true"]')).toHaveCount(made.length); // nowhere else
  await expect(group.getByTestId("gary-mark")).toHaveCount(made.length);
  await expect(group.getByTestId("made-unread")).toHaveText("1 new"); // the photos: failed, not opened
  await expect(pane.locator('[data-orchestrator="true"]')).toHaveCount(0); // his chat has its page
  await expect(mark(page, "Upgrade the database")).toHaveAttribute("aria-label", "waits for your approval");
  await expect(mark(page, "Plan the Lisbon trip")).toHaveAttribute("aria-label", "waits for your answer");
  await expect(mark(page, "Rename the invoices")).toHaveAttribute("data-mark", "run");
  await expect(rowOf(page, "Plan the Lisbon trip").getByTestId("session-agent")).toHaveText("Merlin");
  await shot(page, info, "list");

  // opened from here it is an ordinary chat, with the line that says whose it is
  await rowOf(page, "Fix the nightly backup").locator(".srow").click();
  await expect(page.getByTestId("made-strip")).toBeVisible();
  await expect(page.getByTestId("session-pane")).toHaveCount(1);
  await expect(page.getByTestId("made-panel")).toHaveCount(0);
  await page.getByTestId("to-gary").click();
  await expect(page.getByTestId("gary-head")).toBeVisible();
});

test("an old link to his chat opens his page, and hidden he has none", async ({ page }, info) => {
  await onePage();
  const main = (await post("/v1/orchestrator")).id;
  await signIn(page);
  await at(page, `#/chat/${main}`);
  await expect(page.getByTestId("gary-head")).toBeVisible();
  expect(await page.evaluate(() => window.location.hash)).toBe("#/gary");
  await api("/v1/config", { method: "PATCH", body: JSON.stringify({ orchestrator: { enabled: false } }) });
  try {
    await page.reload();
    await expect(page.getByTestId("gary-hidden")).toContainText("Settings");
    const bar = info.project.name === "phone" ? page.getByTestId("tabbar") : page.getByTestId("rail");
    await expect(bar.locator('[data-place="gary"]')).toHaveCount(0);
  } finally {
    await api("/v1/config", { method: "PATCH", body: JSON.stringify({ orchestrator: { enabled: true } }) });
  }
});
