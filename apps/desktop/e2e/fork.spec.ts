/**
 * Forking a chat in the web UI (docs/design/fork.md), against a real daemon and a fake model (no
 * real model call): Fork from here under an answer makes a new chat with the chat up to that
 * answer and opens it; the new chat says where it came from and goes on by itself; the original
 * is left as it was. Desktop at 1440 px (the button shows on hover) and a 390 px phone with touch
 * (it is always there), in Gary's dark theme and a light one.
 *
 *   python -m tests.fake_compaction_model --port 7702
 *   GARY_HOME=<throwaway> gary serve --port 7701
 *       # its config: model = "lokal/compact-test", [providers.lokal] type = "openai",
 *       # base_url = "http://127.0.0.1:7702/v1", [memory] enabled = false,
 *       # [security] sandbox = false, [serve] web = true
 *   GARY_E2E_FORK_HOME=<that home> npm run e2e:fork
 *
 *   GARY_E2E_FORK_URL / _HOME     the daemon and its home
 *   GARY_E2E_THEME                a theme id to wear (file/paper is made here: a light one)
 *   GARY_E2E_SHOTS                where the PNGs go
 */

import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const URL = (process.env.GARY_E2E_FORK_URL ?? "http://127.0.0.1:7701").replace(/\/$/, "");
const HOME = process.env.GARY_E2E_FORK_HOME;
const TOKEN = HOME && existsSync(join(HOME, "serve.token")) ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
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
  expect((await api("/v1/health")).api).toBeGreaterThanOrEqual(34);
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
  await api("/v1/themes/active", { method: "PUT", body: JSON.stringify({ id: "gary" }) });
});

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

test("Fork from here makes a new chat up to that answer, opens it, and leaves the original", async ({ page }, info) => {
  const title = `Backups ${info.project.name} ${scheme}`;
  const original = await seedChat(title);
  const before = (await api(`/v1/sessions/${original}?messages=1`)).messages;
  expect(before).toHaveLength(4);

  await signIn(page);
  await openChat(page, original);
  const answers = page.locator(".m.gary");
  await expect(answers).toHaveCount(2);
  const first = answers.first();
  const fork = first.getByTestId("fork-answer");
  if (phone(info)) {
    // no hover on a touch screen: the button is always there
    await expect(fork).toBeVisible();
    expect(Number(await fork.evaluate((el) => getComputedStyle(el.parentElement!).opacity))).toBe(1);
  } else {
    // quiet until the answer is pointed at
    await page.mouse.move(5, 5);
    expect(Number(await fork.evaluate((el) => getComputedStyle(el.parentElement!).opacity))).toBe(0);
    await first.hover();
    await expect.poll(() => fork.evaluate((el) => Number(getComputedStyle(el.parentElement!).opacity))).toBe(1);
  }
  // measured, not only seen: the button sits under the answer's words, inside its column and on
  // screen, and its words are not cut
  const box = (await fork.boundingBox())!;
  const words = (await first.locator(".md").last().boundingBox())!;
  const column = (await first.locator(".gcol").boundingBox())!;
  expect(box.y).toBeGreaterThanOrEqual(words.y + words.height - 1);
  expect(box.x).toBeGreaterThanOrEqual(column.x - 1);
  expect(box.x + box.width).toBeLessThanOrEqual(column.x + column.width + 1);
  expect(box.x + box.width).toBeLessThanOrEqual(page.viewportSize()!.width);
  expect(await fork.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  writeFileSync(join(SHOTS, `${info.project.name}-${scheme}-fork-box.json`), JSON.stringify({ box, words, column }));
  await shot(page, info, "fork-button");

  await fork.click();
  await expect(page).not.toHaveURL(new RegExp(`${original}$`));
  await expect(page.getByTestId("chat-title")).toHaveText(`${title} (fork)`);
  await expect(page.getByTestId("forked-from")).toContainText(`Forked from ${title}`);
  await expect(page.locator(".m.gary")).toHaveCount(1);
  await expect(page.getByTestId("user-message")).toHaveCount(1);
  await shot(page, info, "forked-chat");

  const forkId = page.url().split("/").pop()!;
  const made = await api(`/v1/sessions/${forkId}?messages=1`);
  expect(made.forked_from).toEqual({ id: original, title, message: 1 });
  expect(made.messages).toEqual(before.slice(0, 2));
  // it shows in the lists like any new chat
  const listed = (await api("/v1/sessions?limit=50")).sessions.map((s: { id: string }) => s.id);
  expect(listed).toContain(forkId);

  // the fork goes on by itself; the original does not change
  // the message box: a textarea, or on a touch screen a text box of its own (MessageInput.tsx)
  await page.locator('[data-part~="composer-input"], [data-testid="rich-input"]').first().fill("Only in the fork, please.");
  await page.getByTestId("send").click();
  await expect(page.getByTestId("user-message")).toHaveCount(2);
  await expect(page.locator(".m.gary")).toHaveCount(2);
  await expect.poll(async () => (await api(`/v1/sessions/${forkId}`)).running).toBe(false);
  expect((await api(`/v1/sessions/${forkId}?messages=1`)).messages).toHaveLength(4);
  expect((await api(`/v1/sessions/${original}?messages=1`)).messages).toEqual(before);

  // the way back to the original
  await page.getByTestId("fork-origin").click();
  await expect(page.getByTestId("chat-title")).toHaveText(title);
  await expect(page.locator(".m.gary")).toHaveCount(2);
  await expect(page.getByTestId("forked-from")).toHaveCount(0);
  await shot(page, info, "original-after-fork");
});
