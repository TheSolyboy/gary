/**
 * Compaction in the web UI, against a real daemon and a fake model (no real model call): the
 * spinner belongs to the chat that is being compacted and to no other, also after a reload and on
 * a second device, also for a compaction the agent starts in the middle of a turn; and the mark
 * on the context meter can be pressed, dragged and moved with the keys, is saved at once, and
 * never compacts a chat behind the owner's back. Desktop and a 390 px phone with touch.
 *
 *   python -m tests.fake_compaction_model --port 7712
 *   GARY_HOME=<throwaway> gary serve --port 7711
 *       # its config: model = "lokal/compact-test", [providers.lokal] type = "openai",
 *       # base_url = "http://127.0.0.1:7712/v1", [compression] context_window = 100000,
 *       # [memory] enabled = false, [security] sandbox = false
 *   GARY_E2E_COMPACT_HOME=<that home> npm run e2e:compaction
 *
 *   GARY_E2E_COMPACT_URL / _HOME / _MODEL   the daemon, its home, the fake model
 *   GARY_E2E_THEME                           a theme id to wear (file/paper is made here: a light one)
 *   GARY_E2E_SHOTS                           where the PNGs go
 */

import { expect, test, type Locator, type Page, type TestInfo } from "@playwright/test";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const URL = (process.env.GARY_E2E_COMPACT_URL ?? "http://127.0.0.1:7711").replace(/\/$/, "");
const FAKE = (process.env.GARY_E2E_COMPACT_MODEL ?? "http://127.0.0.1:7712").replace(/\/$/, "");
const HOME = process.env.GARY_E2E_COMPACT_HOME;
const TOKEN = HOME && existsSync(join(HOME, "serve.token")) ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const THEME = process.env.GARY_E2E_THEME ?? "gary";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots", "compaction");

test.skip(!TOKEN, "set GARY_E2E_COMPACT_HOME to a throwaway Gary home and run the fake model");
test.describe.configure({ mode: "serial" });
mkdirSync(SHOTS, { recursive: true });

const phone = (info: TestInfo) => info.project.name === "phone";
const scheme = THEME === "gary" ? "dark" : "light";

// --- the daemon and the fake model ------------------------------------------------------------

async function api<T = any>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(URL + path, {
    ...init,
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
  });
  const text = await response.text();
  if (!response.ok) throw new Error(`${path}: ${response.status} ${text}`);
  return (text ? JSON.parse(text) : null) as T;
}

const fake = async (body: object = {}): Promise<any> => {
  const response = await fetch(`${FAKE}/_fake`, { method: Object.keys(body).length ? "POST" : "GET", body: Object.keys(body).length ? JSON.stringify(body) : undefined });
  return response.json();
};

const threshold = async (): Promise<number> => (await api("/v1/config")).compression.threshold;

/** A chat of 14 exchanges whose last answer reported `used` tokens (the window is 100,000). */
async function seedChat(title: string, used: number, exchanges = 14): Promise<string> {
  const session = await api("/v1/sessions", { method: "POST", body: "{}" });
  const filler = "The notes say where things are kept and what was decided. ".repeat(9);
  for (let i = 0; i < exchanges; i++) {
    await fake({ context: i === exchanges - 1 ? used : 20_000 });
    const text = i === 0 ? `${title}\n${filler}` : `${filler} (${i})`;
    const response = await fetch(`${URL}/v1/sessions/${session.id}/turns`, {
      method: "POST",
      headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    await response.text(); // the stream ends with the turn
  }
  return session.id;
}

test.beforeAll(async () => {
  // a light theme, for the pictures made in it
  const dir = join(HOME!, "themes", "paper");
  mkdirSync(dir, { recursive: true });
  writeFileSync(
    join(dir, "gary-theme.json"),
    JSON.stringify({
      gary_theme: 2,
      name: "Paper",
      author: "tests",
      colors: { bg: "#f6f1ea", accent: "#c4601a", text: "#2a211b" },
    }),
  );
  await api("/v1/themes/active", { method: "PUT", body: JSON.stringify({ id: THEME }) });
});

test.afterEach(async () => {
  await fake({ hold: false });
  await api("/v1/config", { method: "PATCH", body: JSON.stringify({ compression: { threshold: 0.5 } }) });
});

test.afterAll(async () => {
  await api("/v1/themes/active", { method: "PUT", body: JSON.stringify({ id: "gary" }) });
});

// --- the page ---------------------------------------------------------------------------------

async function signIn(page: Page) {
  await page.goto(URL + "/");
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

/** Open a chat the way a link does, without reloading the page the app is in. */
async function openChat(page: Page, id: string) {
  await page.evaluate((to) => {
    window.location.hash = `#/sessions/${to}`;
  }, id);
  await expect(page.getByTestId("chat-title")).toBeVisible();
}

/** The context card: a column of its own on a desktop, opened from the top bar on a phone. */
async function context(page: Page, info: TestInfo): Promise<Locator> {
  const card = page.getByTestId("context-card");
  if (phone(info) && !(await card.isVisible())) await page.getByTestId("context-toggle").click();
  await expect(card).toBeVisible();
  // a session's numbers are drawn once it has loaded
  await expect(page.getByTestId("compact-at")).toContainText("compacts at");
  return card;
}

async function shot(page: Page, info: TestInfo, name: string) {
  await page.waitForTimeout(400);
  await page.screenshot({ path: join(SHOTS, `${info.project.name}-${scheme}-${name}.png`) });
}

const meter = (page: Page) => page.getByRole("slider", { name: "Compaction threshold" });

/** Where on the meter a level is, in page pixels. */
async function xAt(page: Page, percent: number) {
  const box = (await meter(page).boundingBox())!;
  // the meter's cells start at its left edge and span its width
  return { x: box.x + (box.width * percent) / 100, y: box.y + box.height - 18, box };
}

/** Drag the mark from where it is to `to` percent (a mouse on a desktop, a finger on a phone).
 * `during` runs while the pointer is still down, to look at the meter then. */
async function drag(page: Page, info: TestInfo, from: number, to: number | { px: number }, during?: () => Promise<void>) {
  const start = await xAt(page, from);
  const endX = typeof to === "number" ? (await xAt(page, to)).x : start.box.x + to.px;
  if (!phone(info)) {
    await page.mouse.move(start.x, start.y);
    await page.mouse.down();
    await page.mouse.move((start.x + endX) / 2, start.y, { steps: 4 });
    await page.mouse.move(endX, start.y, { steps: 4 });
    await during?.();
    await page.mouse.up();
    return;
  }
  const cdp = await page.context().newCDPSession(page);
  const touch = (type: "touchStart" | "touchMove" | "touchEnd", x: number) =>
    cdp.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x, y: start.y }] });
  await touch("touchStart", start.x);
  for (let i = 1; i <= 8; i++) await touch("touchMove", start.x + ((endX - start.x) * i) / 8);
  await during?.();
  await touch("touchEnd", endX);
  await cdp.detach();
}

const compactButton = (page: Page) => page.getByTestId("compact");

// --- the spinner follows its own chat ---------------------------------------------------------

test("the spinner shows only in the chat that is being compacted, and is true after a reload and on a second device", async ({ page, browser }, info) => {
  const busy = await seedChat("Alpha chat", 60_000);
  const quiet = await seedChat("Bravo chat", 25_000);
  await fake({ hold: true, summaries: 0 });

  await signIn(page);
  await openChat(page, busy);
  await context(page, info);
  await expect(compactButton(page)).toHaveText(/Compact now/);
  await shot(page, info, "compact-at-rest");
  await compactButton(page).click();
  await expect(compactButton(page)).toContainText("Compacting");
  await expect(compactButton(page)).toBeDisabled();
  expect((await fake()).waiting).toBe(1);
  await shot(page, info, "compacting-this-chat");

  // another chat: no spinner, and Compact works there
  await openChat(page, quiet);
  await context(page, info);
  await expect(compactButton(page)).toHaveText(/Compact now/);
  await expect(compactButton(page)).toBeEnabled();
  await shot(page, info, "other-chat-not-compacting");
  expect((await api(`/v1/sessions/${busy}`)).compacting).toBe(true);
  expect((await api(`/v1/sessions/${quiet}`)).compacting).toBe(false);
  expect((await api("/v1/status")).compacting).toEqual([busy]);

  // back: still being compacted, truthfully
  await openChat(page, busy);
  await context(page, info);
  await expect(compactButton(page)).toContainText("Compacting");
  if (phone(info)) await expect(page.getByTestId("context-toggle")).toHaveAttribute("aria-label", "Context, compacting");

  // a reload of the page
  await page.reload();
  await expect(page.getByTestId("chat-title")).toBeVisible();
  await context(page, info);
  await expect(compactButton(page)).toContainText("Compacting");

  // a second device
  const second = await browser.newContext({ ...info.project.use, colorScheme: "dark" });
  const other = await second.newPage();
  await signIn(other);
  await openChat(other, busy);
  await context(other, info);
  await expect(compactButton(other)).toContainText("Compacting");
  await openChat(other, quiet);
  await context(other, info);
  await expect(compactButton(other)).toHaveText(/Compact now/);
  await openChat(other, busy);
  await context(other, info);

  // pressed again, by another device, while it runs: it waits for the first and starts no second
  const again = fetch(`${URL}/v1/sessions/${busy}/compact`, { method: "POST", headers: { Authorization: `Bearer ${TOKEN}` } });
  await page.waitForTimeout(300);
  expect((await fake()).summaries).toBe(1);

  await fake({ hold: false });
  expect((await (await again).json()).result.summarized).toBe(true);
  await expect(compactButton(page)).toHaveText(/Compact now/);
  await expect(compactButton(other)).toHaveText(/Compact now/);
  // the device that was watching learns what it did
  await expect(other.getByText("Compacted the session")).toBeVisible();
  await expect(page.getByText("Compacted the session")).toBeVisible();
  await shot(page, info, "compacted");
  expect((await fake()).summaries).toBe(1);
  expect((await api("/v1/status")).compacting).toEqual([]);
  await second.close();
});

test("a compaction that ends while another chat is open leaves no spinner anywhere", async ({ page }, info) => {
  const busy = await seedChat("Foxtrot chat", 60_000);
  const quiet = await seedChat("Golf chat", 25_000);
  await fake({ hold: true, summaries: 0 });
  await signIn(page);
  await openChat(page, busy);
  await context(page, info);
  await compactButton(page).click();
  await expect(compactButton(page)).toContainText("Compacting");
  await openChat(page, quiet);
  await context(page, info);
  await expect(compactButton(page)).toHaveText(/Compact now/);

  await fake({ hold: false });
  await expect.poll(async () => (await api("/v1/status")).compacting).toEqual([]);
  await page.waitForTimeout(500); // the window's own request has its answer
  await expect(compactButton(page)).toHaveText(/Compact now/);
  await expect(page.getByText("Compacted the session")).toHaveCount(0); // what A did is not said in B
  await openChat(page, busy);
  await context(page, info);
  await expect(compactButton(page)).toHaveText(/Compact now/);
  await expect(compactButton(page)).toBeEnabled();
});

test("Compact asked for twice from the window starts one compaction", async ({ page }, info) => {
  const busy = await seedChat("Delta chat", 60_000);
  await fake({ hold: true, summaries: 0 });
  let posts = 0;
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().endsWith("/compact")) posts++;
  });
  await signIn(page);
  await openChat(page, busy);
  await context(page, info);
  const button = compactButton(page);
  await button.click();
  await expect(button).toContainText("Compacting");
  await expect(button).toBeDisabled();
  // the other way to ask, /compress in the message box, while it runs
  if (phone(info)) await page.getByTestId("context-toggle").click();
  await page.getByLabel("Message").fill("/compress");
  await page.getByTestId("send").click();
  await page.waitForTimeout(500);
  expect(posts).toBe(1);
  expect((await fake()).summaries).toBe(1);
  await fake({ hold: false });
  await context(page, info);
  await expect(compactButton(page)).toHaveText(/Compact now/);
  expect(posts).toBe(1);
  expect((await fake()).summaries).toBe(1);
});

test("a compaction the agent starts in the middle of a turn shows as well, here and on a second device", async ({ page, browser }, info) => {
  const chat = await seedChat("Echo chat", 20_000);
  const file = join(HOME!, "notes.txt");
  writeFileSync(file, "Notes the agent reads.\n");
  await fake({ hold: true, summaries: 0, midturn: 60_000 });
  const second = await browser.newContext({ ...info.project.use, colorScheme: "dark" });
  const other = await second.newPage();
  await signIn(other);
  await openChat(other, chat);

  await signIn(page);
  await openChat(page, chat);
  await context(page, info);
  await expect(compactButton(page)).toHaveText(/Compact now/);
  if (phone(info)) await page.keyboard.press("Escape");
  await page.getByLabel("Message").fill(`mid-turn read ${file}`);
  await page.getByTestId("send").click();

  // the turn reads the file, its context is then over the mark, and the agent compacts it
  await expect.poll(async () => (await fake()).waiting, { timeout: 30_000 }).toBe(1);
  expect((await api(`/v1/sessions/${chat}`)).running).toBe(true);
  expect((await api(`/v1/sessions/${chat}`)).compacting).toBe(true);
  await context(page, info);
  await expect(compactButton(page)).toContainText("Compacting");
  await shot(page, info, "agent-compacting-mid-turn");
  await context(other, info);
  await expect(compactButton(other)).toContainText("Compacting");

  await fake({ hold: false });
  await expect(page.getByText("I read it.")).toBeVisible({ timeout: 30_000 });
  await expect(compactButton(page)).toHaveText(/Compact now/);
  await expect(page.getByText("Compacted the session")).toBeVisible();
  expect((await api(`/v1/sessions/${chat}`)).compacting).toBe(false);
  await second.close();
});

// --- the mark on the meter --------------------------------------------------------------------

test("pressing and dragging on the meter moves the mark, shows the percentage and saves at once", async ({ page }, info) => {
  const chat = await seedChat("Foxtrot chat", 25_000);
  await signIn(page);
  await openChat(page, chat);
  await context(page, info);
  await expect(meter(page)).toHaveAttribute("aria-valuenow", "50");
  await expect(page.getByTestId("compact-at")).toHaveText("compacts at 50%");
  await shot(page, info, "meter-at-rest");

  await drag(page, info, 50, 35, async () => {
    // while it is down: the number is up, nothing is saved yet
    const level = () => meter(page).getAttribute("aria-valuenow").then(Number);
    // (a finger's last move may still be on its way)
    await expect.poll(async () => Math.abs((await level()) - 35)).toBeLessThanOrEqual(1);
    const now = await level();
    await expect(page.getByTestId("compact-handle")).toHaveText(`${now}%`);
    await expect(page.getByTestId("compact-at")).toHaveText(`compacts at ${now}%`);
    expect(await threshold()).toBe(0.5);
    await shot(page, info, "meter-dragging");
  });
  const saved = Number(await meter(page).getAttribute("aria-valuenow"));
  await expect.poll(threshold).toBeCloseTo(saved / 100, 5);
  expect(saved).toBeGreaterThanOrEqual(34);
  expect(saved).toBeLessThanOrEqual(36);
  expect(readFileSync(join(HOME!, "config.toml"), "utf8")).toContain(`threshold = ${saved / 100}`);
  await shot(page, info, "meter-saved");

  // the default for every chat, and kept: after a reload and in another chat
  await page.reload();
  await context(page, info);
  await expect(meter(page)).toHaveAttribute("aria-valuenow", String(saved));
  const other = await seedChat("Golf chat", 10_000, 2);
  await openChat(page, other);
  await context(page, info);
  await expect(meter(page)).toHaveAttribute("aria-valuenow", String(saved));
  expect((await api(`/v1/sessions/${other}`)).compact_at).toBe(saved * 1000);
});

test("the mark is held between 20 and 90 percent, however far the pointer goes", async ({ page }, info) => {
  const chat = await seedChat("Hotel chat", 25_000);
  await signIn(page);
  await openChat(page, chat);
  await context(page, info);
  await drag(page, info, 50, { px: -400 }, async () => {
    await expect(meter(page)).toHaveAttribute("aria-valuenow", "20");
    await expect(page.getByTestId("compact-handle")).toHaveText("20%");
  });
  await expect.poll(threshold).toBe(0.2);
  await drag(page, info, 20, { px: 5000 }, async () => {
    await expect(meter(page)).toHaveAttribute("aria-valuenow", "90");
  });
  await expect.poll(threshold).toBe(0.9);
  await expect(page.getByTestId("compact-at")).toHaveText("compacts at 90%");
  // the daemon holds the same bounds for anyone who asks it directly
  for (const value of [0.1, 0.95, 1]) {
    await expect(api("/v1/config", { method: "PATCH", body: JSON.stringify({ compression: { threshold: value } }) })).rejects.toThrow("400");
  }
});

test("the keyboard moves the mark and a screen reader can read it", async ({ page }, info) => {
  test.skip(phone(info), "a physical keyboard: the desktop project");
  const chat = await seedChat("India chat", 25_000);
  await signIn(page);
  await openChat(page, chat);
  await context(page, info);
  const slider = page.getByRole("slider", { name: "Compaction threshold" });
  await expect(slider).toHaveAttribute("aria-valuemin", "20");
  await expect(slider).toHaveAttribute("aria-valuemax", "90");
  await expect(slider).toHaveAttribute("aria-valuetext", "50 percent of the context window");
  await slider.focus();
  await page.keyboard.press("Home");
  await expect(slider).toHaveAttribute("aria-valuenow", "20");
  for (let i = 0; i < 3; i++) await page.keyboard.press("ArrowRight");
  await expect(slider).toHaveAttribute("aria-valuenow", "23");
  await shot(page, info, "meter-keyboard");
  await expect.poll(threshold).toBe(0.23); // held keys save once, when they pause
  await page.keyboard.press("Shift+ArrowRight");
  await expect.poll(threshold).toBe(0.33);
  await page.keyboard.press("End");
  await expect.poll(threshold).toBe(0.9);
  await page.keyboard.press("PageDown");
  await expect.poll(threshold).toBe(0.8);
  await expect(slider).toHaveAttribute("aria-valuetext", "80 percent of the context window");
});

test("a mark below what the chat uses compacts nothing, says so, and compacts with the next message", async ({ page }, info) => {
  const chat = await seedChat("Juliet chat", 25_000);
  await fake({ summaries: 0 });
  const before = (await api(`/v1/sessions/${chat}?messages=1`)).messages.length;
  await signIn(page);
  await openChat(page, chat);
  await context(page, info);
  await expect(page.getByTestId("over-the-mark")).toHaveCount(0);

  await drag(page, info, 50, { px: -400 }, async () => {
    // already while it is dragged: this chat is over the mark
    await expect(page.getByTestId("over-the-mark")).toContainText("Over the mark");
    await shot(page, info, "over-the-mark-dragging");
  });
  await expect.poll(threshold).toBe(0.2);
  const note = page.getByTestId("over-the-mark");
  await expect(note).toHaveText("Over the mark. This chat is compacted with your next message.");
  await shot(page, info, "over-the-mark");
  await page.waitForTimeout(800);
  // nothing was compacted behind his back: no summary asked for, no message changed
  expect((await fake()).summaries).toBe(0);
  expect((await api(`/v1/sessions/${chat}?messages=1`)).messages.length).toBe(before);
  expect((await api(`/v1/sessions/${chat}`)).compact_due).toBe(true);

  // moved back above what it uses: the note goes
  await drag(page, info, 20, 60);
  await expect(page.getByTestId("over-the-mark")).toHaveCount(0);
  await drag(page, info, 60, { px: -400 });
  await expect(note).toBeVisible();

  // the next message compacts it
  if (phone(info)) await page.keyboard.press("Escape");
  await fake({ context: 12_000 });
  await page.getByLabel("Message").fill("Carry on.");
  await page.getByTestId("send").click();
  await expect(page.getByText("Compacted the session")).toBeVisible({ timeout: 30_000 });
  expect((await fake()).summaries).toBe(1);
});

test("a save that fails puts the mark back and says why", async ({ page }, info) => {
  const chat = await seedChat("Kilo chat", 25_000);
  await signIn(page);
  await openChat(page, chat);
  await context(page, info);
  await page.route("**/v1/config", (route) =>
    route.request().method() === "PATCH"
      ? route.fulfill({ status: 400, contentType: "application/json", body: JSON.stringify({ error: "compression threshold must be a number from 0.2 to 0.9" }) })
      : route.continue(),
  );
  await drag(page, info, 50, 40);
  await expect(page.getByTestId("banner")).toContainText("compression threshold must be a number");
  await expect(meter(page)).toHaveAttribute("aria-valuenow", "50");
  await expect(page.getByTestId("compact-at")).toHaveText("compacts at 50%");
  await shot(page, info, "meter-save-failed");
  expect(await threshold()).toBe(0.5);
});
