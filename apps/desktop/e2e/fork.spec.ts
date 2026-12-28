/**
 * Forking a chat in the web UI (docs/design/fork.md), against a real daemon and a fake model (no
 * real model call): Fork in a chat's menu in the list of chats (beside Pin) makes a new chat with
 * the whole chat and opens it at the top of the list; the new chat says where it came from and
 * goes on by itself; the original is left as it was. While a turn runs in a chat, its Fork is
 * there but disabled, with the reason under it. No "Fork from here" under the answers any more.
 * Desktop at 1440 px and a 390 px phone with touch (the list opens from the top bar), in Gary's
 * dark theme and a light one.
 *
 *   python -m tests.fake_compaction_model --port 7702
 *   GARY_HOME=<throwaway> gary serve --port 7701
 *       # its config: model = "lokal/compact-test", [providers.lokal] type = "openai",
 *       # base_url = "http://127.0.0.1:7702/v1", [memory] enabled = false,
 *       # [security] sandbox = false, [serve] web = true
 *   GARY_E2E_FORK_HOME=<that home> npm run e2e:fork
 *
 *   GARY_E2E_FORK_URL / _HOME     the daemon and its home
 *   GARY_E2E_FORK_MODEL           the fake model (http://127.0.0.1:7702): it holds a turn
 *   GARY_E2E_THEME                a theme id to wear (file/paper is made here: a light one)
 *   GARY_E2E_SHOTS                where the PNGs go
 */

import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const URL = (process.env.GARY_E2E_FORK_URL ?? "http://127.0.0.1:7701").replace(/\/$/, "");
const HOME = process.env.GARY_E2E_FORK_HOME;
const TOKEN = HOME && existsSync(join(HOME, "serve.token")) ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const MODEL = (process.env.GARY_E2E_FORK_MODEL ?? "http://127.0.0.1:7702").replace(/\/$/, "");
const THEME = process.env.GARY_E2E_THEME ?? "gary";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots", "fork");

test.skip(!TOKEN, "set GARY_E2E_FORK_HOME to a throwaway Gary home and run the fake model");
test.describe.configure({ mode: "serial" });
mkdirSync(SHOTS, { recursive: true });

const phone = (info: TestInfo) => info.project.name === "phone";
const scheme = THEME === "gary" ? "dark" : "light";

async function api<T = any>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(URL + path, {
    ...init,
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
  });
  const text = await response.text();
  if (!response.ok) throw new Error(`${path}: ${response.status} ${text}`);
  return (text ? JSON.parse(text) : null) as T;
}

/** A chat of two questions and their answers, named `title`. */
async function seedChat(title: string): Promise<string> {
  const session = await api("/v1/sessions", { method: "POST", body: "{}" });
  for (const text of [`${title}: where are the backups kept?`, "And how often do they run?"]) {
    const response = await fetch(`${URL}/v1/sessions/${session.id}/turns`, {
      method: "POST",
      headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    await response.text(); // the stream ends with the turn
  }
  await api(`/v1/sessions/${session.id}/title`, { method: "POST", body: JSON.stringify({ title }) });
  return session.id;
}

test.beforeAll(async () => {
  expect((await api("/v1/health")).api).toBeGreaterThanOrEqual(35);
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

test.afterAll(async () => {
  await holdTurns(false);
  await api("/v1/themes/active", { method: "PUT", body: JSON.stringify({ id: "gary" }) });
});

/** Hold every chat answer of the fake model (a turn that runs until let go), or let them go. */
async function holdTurns(hold: boolean) {
  await fetch(`${MODEL}/_fake`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ turn_hold: hold }),
  });
}

async function signIn(page: Page) {
  await page.goto(URL + "/");
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

async function openChat(page: Page, id: string) {
  await page.evaluate((to) => {
    window.location.hash = `#/sessions/${to}`;
  }, id);
  await expect(page.getByTestId("chat-title")).toBeVisible();
}

async function shot(page: Page, info: TestInfo, name: string) {
  await page.waitForTimeout(400);
  await page.screenshot({ path: join(SHOTS, `${info.project.name}-${scheme}-${name}.png`) });
}

/** The list of chats: beside the chat on the desktop, from the top bar on a phone. */
async function sessionList(page: Page, info: TestInfo) {
  const pane = page.getByTestId("session-pane");
  if (phone(info)) {
    // folded away beside the screen until the top bar's Sessions opens it
    const toggle = page.getByTestId("sessions-toggle");
    if ((await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
    await expect(page.getByTestId("sessions-scrim")).toHaveCSS("pointer-events", "auto");
    // and until it has stopped sliding in: a forced click on a moving row lands beside its button
    await expect.poll(() => pane.evaluate((el) => el.getAnimations().length)).toBe(0);
  }
  await expect(pane).toBeVisible();
  await expect(pane).toBeInViewport();
  return pane;
}

/** Open the menu of the chat named `title` in the list (its ... button) and return Fork. */
async function forkItem(page: Page, info: TestInfo, title: string) {
  const pane = await sessionList(page, info);
  const row = pane.getByTestId("session-row").filter({ hasText: new RegExp(`^${title}`) }).first();
  await expect(row).toBeVisible();
  if (!phone(info)) await row.hover();
  await row.getByTestId("session-more").click({ force: true });
  await expect(page.getByTestId("session-menu")).toBeVisible();
  return page.getByTestId("session-fork");
}

test("Fork in a chat's menu makes a new chat with the whole chat, opens it at the top, and leaves the original", async ({
  page,
}, info) => {
  const title = `Backups ${info.project.name} ${scheme}`;
  const original = await seedChat(title);
  const before = (await api(`/v1/sessions/${original}?messages=1`)).messages;
  expect(before).toHaveLength(4);

  await signIn(page);
  await openChat(page, original);
  // no fork control under the answers any more
  await expect(page.locator(".m.gary")).toHaveCount(2);
  await expect(page.getByTestId("fork-answer")).toHaveCount(0);
  await expect(page.getByText("Fork from here")).toHaveCount(0);

  const fork = await forkItem(page, info, title);
  const menu = page.getByTestId("session-menu");
  // beside Pin, with an icon of the same family, enabled
  const items = await menu.getByRole("menuitem").allTextContents();
  expect(items.map((item) => item.trim())).toEqual(["Rename", "Pin", "Fork", "Delete"]);
  await expect(fork).toBeEnabled();
  await expect(menu.getByTestId("session-fork-why")).toHaveCount(0);
  const icon = async (id: string) =>
    menu.getByTestId(id).locator("svg").evaluate((el) => [el.getAttribute("class"), el.getAttribute("stroke-width")]);
  expect(await icon("session-fork")).toEqual(await icon("session-pin"));
  // measured, not only seen: the menu is on screen and Fork's word is not cut
  const box = (await menu.boundingBox())!;
  const item = (await fork.boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(page.viewportSize()!.width);
  expect(box.y + box.height).toBeLessThanOrEqual(page.viewportSize()!.height);
  expect(item.x).toBeGreaterThanOrEqual(box.x);
  expect(item.x + item.width).toBeLessThanOrEqual(box.x + box.width + 1);
  expect(await fork.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  writeFileSync(join(SHOTS, `${info.project.name}-${scheme}-fork-menu-box.json`), JSON.stringify({ box, item }));
  await shot(page, info, "fork-menu");

  await fork.click();
  await expect(page).not.toHaveURL(new RegExp(`${original}$`));
  await expect(page.getByTestId("chat-title")).toHaveText(`${title} (fork)`);
  await expect(page.getByTestId("forked-from")).toContainText(`Forked from ${title}`);
  // the whole chat: both questions and both answers
  await expect(page.locator(".m.gary")).toHaveCount(2);
  await expect(page.getByTestId("user-message")).toHaveCount(2);

  const forkId = decodeURIComponent(page.url().split("/").pop()!);
  const made = await api(`/v1/sessions/${forkId}?messages=1`);
  expect(made.forked_from).toEqual({ id: original, title, message: 3 });
  expect(made.messages).toEqual(before);
  // right under the chat it was made from, set in, and the one open; the two at the top of the
  // list (nothing is pinned in this home)
  const pane = await sessionList(page, info);
  const family = pane.getByTestId("session-family").first();
  const rows = family.getByTestId("session-row");
  await expect(rows).toHaveCount(2);
  await expect(pane.getByTestId("session-row").first()).toContainText(title);
  await expect(rows.nth(1)).toContainText(`${title} (fork)`);
  await expect(rows.nth(1).locator(".srow")).toHaveClass(/\bsel\b/);
  const [head, under] = [(await rows.nth(0).boundingBox())!, (await rows.nth(1).boundingBox())!];
  expect(under.x).toBeGreaterThan(head.x + 10);
  expect(under.y - (head.y + head.height)).toBeLessThan(6);
  await shot(page, info, "forked-chat");
  if (phone(info)) {
    await rows.nth(1).locator(".srow").click();
    await expect(pane).toBeHidden();
  }

  // the fork goes on by itself; the original does not change
  // the message box: a textarea, or on a touch screen a text box of its own (MessageInput.tsx)
  await page.locator('[data-part~="composer-input"], [data-testid="rich-input"]').first().fill("Only in the fork, please.");
  await page.getByTestId("send").click();
  await expect(page.getByTestId("user-message")).toHaveCount(3);
  await expect(page.locator(".m.gary")).toHaveCount(3);
  await expect.poll(async () => (await api(`/v1/sessions/${forkId}`)).running).toBe(false);
  expect((await api(`/v1/sessions/${forkId}?messages=1`)).messages).toHaveLength(6);
  expect((await api(`/v1/sessions/${original}?messages=1`)).messages).toEqual(before);

  // the way back to the original
  await page.getByTestId("forked-from").getByTestId("fork-origin").click();
  await expect(page.getByTestId("chat-title")).toHaveText(title);
  await expect(page.locator(".m.gary")).toHaveCount(2);
  await expect(page.getByTestId("forked-from")).toHaveCount(0);
  await shot(page, info, "original-after-fork");

  // folded away, also after a reload; and out again
  await sessionList(page, info);
  const fold = family.getByTestId("session-forks");
  await expect(fold).toHaveAttribute("aria-expanded", "true");
  await fold.click();
  await expect(rows).toHaveCount(1);
  await page.reload();
  await sessionList(page, info);
  await expect(fold).toHaveAttribute("aria-expanded", "false");
  await expect(rows).toHaveCount(1);
  await fold.click();
  await expect(rows).toHaveCount(2);
});

test("while a turn runs in a chat, its Fork is disabled and says why", async ({ page }, info) => {
  const title = `Busy ${info.project.name} ${scheme}`;
  const busy = await seedChat(title);
  await holdTurns(true);
  const turn = fetch(`${URL}/v1/sessions/${busy}/turns`, {
    method: "POST",
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
    body: JSON.stringify({ text: "One more, and take your time." }),
  }).then((response) => response.text());
  try {
    await expect.poll(async () => (await api(`/v1/sessions/${busy}`)).running).toBe(true);
    const count = (await api("/v1/sessions?limit=200")).sessions.length;

    await signIn(page);
    await openChat(page, busy);
    const fork = await forkItem(page, info, title);
    await expect(fork).toBeDisabled();
    const why = page.getByTestId("session-fork-why");
    await expect(why).toHaveText("A turn is running. Fork when it ends.");
    await expect(fork).toHaveAttribute("title", "A turn is running. Fork when it ends.");
    await expect(fork).toHaveAttribute("aria-describedby", "session-fork-why");
    // the reason sits under Fork, inside the menu, its words not cut
    const menu = (await page.getByTestId("session-menu").boundingBox())!;
    const item = (await fork.boundingBox())!;
    const note = (await why.boundingBox())!;
    expect(note.y + note.height / 2).toBeGreaterThan(item.y + item.height);
    expect(note.x + note.width).toBeLessThanOrEqual(menu.x + menu.width + 1);
    expect(menu.y + menu.height).toBeLessThanOrEqual(page.viewportSize()!.height);
    await shot(page, info, "fork-menu-running");
    // a press does nothing
    await fork.click({ force: true });
    expect((await api("/v1/sessions?limit=200")).sessions.length).toBe(count);
    expect((await api(`/v1/sessions/${busy}/fork`, { method: "POST", body: "{}" }).catch((e: Error) => e.message))).toMatch(/409/);
  } finally {
    await holdTurns(false);
    await turn;
  }
  // once the turn has ended, Fork can be pressed
  await expect.poll(async () => (await api(`/v1/sessions/${busy}`)).running).toBe(false);
  await page.reload();
  await expect(page.getByTestId("chat-title")).toHaveText(title);
  const again = await forkItem(page, info, title);
  await expect(again).toBeEnabled();
  await expect(page.getByTestId("session-fork-why")).toHaveCount(0);
});
