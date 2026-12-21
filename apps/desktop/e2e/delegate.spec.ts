/**
 * Delegation that does not block the chat (docs/design/agentic.md, API 36), in the web UI against
 * a real daemon and a fake model (no real model call): a message that delegates is answered at
 * once while the subagent works; a second message is answered while it still works, its card
 * live with Stop; then the delegate turn arrives with its note and Gary's report, the card done.
 * Desktop at 1440 px and a 390 px phone with touch.
 *
 *   python -m tests.fake_compaction_model --port 7722
 *   GARY_HOME=<throwaway> gary serve --port 7721
 *       # its config: model = "lokal/compact-test", [providers.lokal] type = "openai",
 *       # base_url = "http://127.0.0.1:7722/v1", [memory] enabled = false,
 *       # [security] sandbox = false, [serve] web = true
 *   GARY_E2E_DELEGATE_HOME=<that home> npm run e2e:delegate
 *
 *   GARY_E2E_DELEGATE_URL / _HOME   the daemon and its home
 *   GARY_E2E_DELEGATE_MODEL         the fake model (it makes a subagent take a while)
 *   GARY_E2E_SHOTS                  where the PNGs go
 */

import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const URL = (process.env.GARY_E2E_DELEGATE_URL ?? "http://127.0.0.1:7721").replace(/\/$/, "");
const MODEL = (process.env.GARY_E2E_DELEGATE_MODEL ?? "http://127.0.0.1:7722").replace(/\/$/, "");
const HOME = process.env.GARY_E2E_DELEGATE_HOME;
const TOKEN = HOME && existsSync(join(HOME, "serve.token")) ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots", "delegate");

test.skip(!TOKEN, "set GARY_E2E_DELEGATE_HOME to a throwaway Gary home and run the fake model");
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

test.beforeAll(async () => {
  expect((await api("/v1/health")).api).toBeGreaterThanOrEqual(36);
  // long enough to talk to Gary meanwhile, short enough for a test
  await fetch(`${MODEL}/_fake`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ child_seconds: 8 }),
  });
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

async function send(page: Page, text: string) {
  // the message box: a textarea, or on a touch screen a text box of its own (MessageInput.tsx)
  await page.locator('[data-part~="composer-input"], [data-testid="rich-input"]').first().fill(text);
  await page.getByTestId("send").click();
}

async function shot(page: Page, info: TestInfo, name: string) {
  await page.waitForTimeout(300);
  await page.screenshot({ path: join(SHOTS, `${info.project.name}-${name}.png`) });
}

test("the chat goes on while a subagent works, and its report comes as a turn of its own", async ({ page }, info) => {
  const session = await api("/v1/sessions", { method: "POST", body: "{}" });
  await signIn(page);
  await openChat(page, session.id);

  await send(page, "delegate: count the lines of the notes");
  const card = page.getByTestId("subagent");
  await expect(card).toHaveCount(1);
  // the turn ended at once: Gary said he handed it off, Send is back, the card still works
  await expect(page.getByText("Handed it off; ask me anything meanwhile.")).toBeVisible();
  await expect(page.getByTestId("send")).toBeVisible();
  await expect(card).toHaveAttribute("data-state", /running|queued/);
  await expect(card.getByTestId("stop-subagent")).toBeVisible();
  expect((await api(`/v1/sessions/${session.id}`)).running).toBe(false);
  await shot(page, info, "handed-off");

  // a second message, answered while the subagent still works
  await send(page, "Meanwhile: what is two and two?");
  await expect(page.getByTestId("user-message")).toHaveCount(2);
  await expect(page.locator(".m.gary").last()).toContainText("Noted.");
  // still working (queued until it says what it does: this one only thinks for a while)
  await expect(card).toHaveAttribute("data-state", /running|queued/);
  await expect(card.getByTestId("stop-subagent")).toBeVisible();
  await shot(page, info, "talking-meanwhile");

  // the delegate turn: a note with the subagent's state, then Gary's report; the card is done
  const note = page.getByTestId("process-note").filter({ hasText: "The subagents you delegated to are done" });
  await expect(note).toHaveText("The subagents you delegated to are done: helper (done).", { timeout: 30_000 });
  await expect(page.getByText("Report: the helper is done.")).toBeVisible();
  await expect(card).toHaveAttribute("data-state", "done");
  await expect(card.getByTestId("stop-subagent")).toHaveCount(0);
  await expect(page.getByTestId("send")).toBeVisible();
  await shot(page, info, "reported");

  // what the daemon stored: the two turns of the owner, then the note and the report
  const stored = (await api(`/v1/sessions/${session.id}?messages=1`)).messages as { role: string; content: { type: string; text?: string }[] }[];
  const texts = stored
    .map((m) => [m.role, m.content.filter((b) => b.type === "text").map((b) => b.text).join("")])
    .filter(([, text]) => text);
  const note2 = texts.findIndex(([role, text]) => role === "user" && String(text).startsWith("[Gary note] The subagents"));
  const meanwhile = texts.findIndex(([, text]) => text === "Meanwhile: what is two and two?");
  expect(meanwhile).toBeGreaterThan(0);
  expect(note2).toBeGreaterThan(meanwhile);
  expect(texts[texts.length - 1]).toEqual(["assistant", "Report: the helper is done."]);
});
