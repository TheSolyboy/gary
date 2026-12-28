/**
 * A long chat is drawn from the bottom (lib/chatWindow.ts), in the web UI against a real daemon and
 * a fake model: it opens at the end with only the end drawn, scrolling up draws more without the
 * text moving, an old message is reached, an answer streams in without moving a reader, find in page
 * gets all of it, and another chat starts at its own end. Desktop and a phone's width.
 *
 *   python -m tests.fake_compaction_model --port 7772
 *   GARY_HOME=<throwaway> gary serve --port 7771      # config as for e2e/compaction.spec.ts
 *   GARY_E2E_GARY_HOME=<that home> GARY_E2E_PYTHON=../../.venv/bin/python npm run e2e:chat-window
 */

import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const URL = (process.env.GARY_E2E_GARY_URL ?? "http://127.0.0.1:7771").replace(/\/$/, "");
const MODEL = (process.env.GARY_E2E_GARY_MODEL ?? "http://127.0.0.1:7772").replace(/\/$/, "");
const HOME = process.env.GARY_E2E_GARY_HOME;
const TOKEN = HOME && existsSync(join(HOME, "serve.token")) ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";

test.skip(!TOKEN, "set GARY_E2E_GARY_HOME to a throwaway Gary home and run the fake model");
test.describe.configure({ mode: "serial" });

const ids: Record<string, string> = {};
const fake = (body: unknown) => fetch(`${MODEL}/_fake`, { method: "POST", body: JSON.stringify(body) });

test.beforeAll(async () => {
  const out = execFileSync(process.env.GARY_E2E_PYTHON ?? "python3", ["e2e/seed_long_chat.py", HOME!], {
    env: { ...process.env, PYTHONPATH: "../.." },
  });
  for (const line of out.toString().trim().split("\n")) {
    const [name, id] = line.split(" ");
    ids[name] = id;
  }
  const slowly = { when: "Stream slowly", says: "Another line of a long answer.\n\n".repeat(200) + "SLOW-END", pieces: 200, every: 0.1 };
  await fake({ rules: [slowly, { when: "Write at length", says: "A long new line of the answer.\n\n".repeat(60) + "NEW-END" }], hold: false, turn_hold: false });
});

async function open(page: Page, name: string, last: string) {
  await page.goto(URL + "/");
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
  await page.evaluate((id) => (location.hash = "#/chat/" + id), ids[name]);
  await expect(page.getByTestId("feed")).toContainText(last);
}

const fromBottom = (page: Page) =>
  page.getByTestId("feed").evaluate((el) => Math.round(el.scrollHeight - el.scrollTop - el.clientHeight));
const drawn = (page: Page) => page.locator('[data-testid="feed"] > .m').count();
/** Scroll to the top of what is drawn until the text is on the page. */
async function upTo(page: Page, text: string) {
  await expect
    .poll(
      async () => {
        await page.getByTestId("feed").evaluate((el) => (el.scrollTop = 0));
        return page.getByText(text).count();
      },
      { timeout: 90_000, intervals: [30] },
    )
    .toBeGreaterThan(0);
}

test("opens at the end with only the end drawn", async ({ page }) => {
  await open(page, "huge", "END-huge-999");
  expect(await drawn(page)).toBeLessThan(60);
  await expect.poll(() => fromBottom(page)).toBeLessThan(2);
  await expect(page.getByText("Question huge-0:")).toHaveCount(0);
});

test("scrolling up draws more, and what was read stays where it was", async ({ page }) => {
  await open(page, "long", "END-long-249");
  const feed = page.getByTestId("feed");
  for (let round = 0; round < 4; round++) {
    const before = await drawn(page);
    // to just inside where more is drawn, and the first question in view noted in the same step
    const seen = await feed.evaluate((el) => {
      el.scrollTop = el.clientHeight;
      const top = el.getBoundingClientRect().top;
      const mark = [...el.querySelectorAll(":scope > .m.me")].find((m) => m.getBoundingClientRect().top > top)!;
      return { text: mark.textContent!, at: mark.getBoundingClientRect().top };
    });
    await expect.poll(() => drawn(page)).toBeGreaterThan(before);
    const now = await page.locator('[data-testid="feed"] > .m.me', { hasText: seen.text }).evaluate((el) => el.getBoundingClientRect().top);
    expect(Math.abs(now - seen.at)).toBeLessThan(2);
  }
});

test("the first message of a long chat is reached", async ({ page }) => {
  await open(page, "long", "END-long-249");
  await upTo(page, "Question long-0:");
  await expect(page.getByTestId("show-earlier")).toHaveCount(0);
});

test("one very long answer is cut inside, and scrolls up the same way", async ({ page }) => {
  await open(page, "answer", "END-answer-149");
  await expect(page.getByText("END-answer-3", { exact: false })).toHaveCount(0);
  await upTo(page, "Question answer-0:");
  await expect(page.getByTestId("answer-portrait")).toHaveCount(1);
});

test("an answer streaming in leaves a reader alone, and is followed from the bottom", async ({ page }) => {
  await open(page, "long", "END-long-249");
  const feed = page.getByTestId("feed");
  const box = page.locator('[data-part~="composer-input"], [data-testid="rich-input"]').first();
  const send = async () => {
    await box.fill("Write at length");
    await page.getByTestId("send").click();
  };
  const answers = () => page.getByText("NEW-END").count();
  const had = await answers();
  // followed from the bottom
  await send();
  await expect.poll(answers).toBe(had + 1);
  await expect.poll(() => fromBottom(page)).toBeLessThan(2);
  // the next is held by the model while the reader goes up, then comes in under him
  await expect(page.getByTestId("send")).toBeVisible();
  await fake({ turn_hold: true });
  try {
    await send();
    await expect(page.getByTestId("stop")).toBeVisible();
    await expect.poll(() => fromBottom(page)).toBeLessThan(2); // sending goes to the bottom
    await page.waitForTimeout(1500); // what flies to the new message has landed
    await feed.evaluate((el) => (el.scrollTop = el.scrollHeight - el.clientHeight - 700));
    await page.waitForTimeout(300);
    const held = await feed.evaluate((el) => ({ at: el.scrollTop, height: el.scrollHeight }));
    await fake({ turn_hold: false });
    await expect.poll(answers).toBe(had + 2);
    await expect(page.getByTestId("send")).toBeVisible();
    const now = await feed.evaluate((el) => ({ at: el.scrollTop, height: el.scrollHeight }));
    expect(now.height).toBeGreaterThan(held.height + 500);
    expect(Math.abs(now.at - held.at)).toBeLessThan(2);
  } finally {
    await fake({ turn_hold: false });
  }
});

test("find in page and select all get the whole chat; another chat starts at its own end", async ({ page }) => {
  await open(page, "medium", "END-medium-49");
  await expect(page.getByText("Question medium-0:")).toHaveCount(0);
  await page.locator("body").click({ position: { x: 5, y: 400 } });
  await page.keyboard.press("Control+f");
  await expect(page.getByText("Question medium-0:")).toHaveCount(1);
  await expect.poll(() => fromBottom(page)).toBeLessThan(2);
  await page.evaluate((id) => (location.hash = "#/chat/" + id), ids.long);
  await expect(page.getByTestId("feed")).toContainText("END-long-249");
  await expect(page.getByText("Question long-0:")).toHaveCount(0);
  await page.evaluate((id) => (location.hash = "#/chat/" + id), ids.short);
  await expect(page.getByText("Question short-0:")).toHaveCount(1);
  await expect(page.getByTestId("show-earlier")).toHaveCount(0);
});

/** A row's menu closes when its own list scrolls, not when the chat beside it does. */
async function menuStays(page: Page, info: TestInfo, chat: string, pane: string, row: string, more: string, menu: string) {
  const list = async () => {
    if (info.project.name !== "phone") return;
    await page.getByTestId("sessions-toggle").click();
    await expect.poll(() => page.getByTestId(pane).evaluate((el) => el.getAnimations().length)).toBe(0);
  };
  const feed = page.getByTestId("feed");
  await page.locator('[data-part~="composer-input"], [data-testid="rich-input"]').first().fill("Stream slowly");
  await page.getByTestId("send").click();
  await expect(feed).toContainText("Another line of a long answer.");
  await list();
  const line = page.getByTestId(pane).getByTestId(row).filter({ hasText: chat }).first();
  if (info.project.name !== "phone") await line.hover();
  await line.getByTestId(more).click();
  await expect(page.getByTestId(menu)).toBeVisible();
  const before = await feed.evaluate((el) => el.scrollTop);
  await page.waitForTimeout(1500);
  expect(await feed.evaluate((el) => el.scrollTop)).toBeGreaterThan(before + 100); // the chat did scroll
  await expect(page.getByTestId(menu)).toBeVisible();
  // its own list: that does close it
  await page.getByTestId(pane).locator(".spane-l").dispatchEvent("scroll");
  await expect(page.getByTestId(menu)).toHaveCount(0);
  await expect(feed).toContainText("SLOW-END", { timeout: 60_000 });
}

test("a chat's menu in the list stays while an answer streams beside it", async ({ page }, info) => {
  await open(page, "medium", "END-medium-49");
  await menuStays(page, info, "Chat short", "session-pane", "session-row", "session-more", "session-menu");
});

test("an orchestrator's menu in its list stays too", async ({ page }, info) => {
  const call = (path: string, body?: unknown) =>
    fetch(URL + path, { method: body ? "POST" : "GET", headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined }).then((r) => r.json());
  const all = (await call("/v1/orchestrators")).orchestrators;
  const one = all[0] ?? (await call("/v1/orchestrators", { name: "Watcher" }));
  await open(page, "short", "END-short-2");
  await page.evaluate((id) => (location.hash = "#/orchestrators/" + id), one.id);
  await expect(page.getByTestId("chat-title")).toHaveText("Watcher");
  // enough there to scroll
  await fetch(`${URL}/v1/sessions/${one.id}/turns`, { method: "POST", headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" }, body: JSON.stringify({ text: "Write at length" }) }).then((r) => r.text());
  await page.reload();
  await expect(page.getByTestId("feed")).toContainText("NEW-END");
  await menuStays(page, info, "Watcher", "orchestrator-pane", "orchestrator-row", "orchestrator-more", "orchestrator-menu");
});
