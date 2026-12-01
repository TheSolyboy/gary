/**
 * Quiff in the transcript (desktop app UI against a real `gary serve`): in a new chat the live
 * Quiff waits in the composer's agent picker; the first send makes it jump out and land under the
 * message, where it works under the newest content of the answer; the composer keeps only a dot.
 * A later send hops it down to the new message. Opening a stored session shows it there at once.
 * At every moment there is exactly one live Quiff (`turn-quiff`), sampled every 50 ms.
 *
 * Needs a daemon whose model is scripted (the fake in the throwaway home: `[S:tool]` runs one
 * terminal call that sleeps `[N:<s>]` seconds, plain prompts stream a few lines over ~4 s).
 *
 *   GARY_E2E_URL / GARY_E2E_HOME   the daemon and its home (for serve.token)
 *   GARY_E2E_SHOTS                 where the PNGs go
 */

import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : (process.env.GARY_E2E_TOKEN ?? "");
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");

test.skip(!TOKEN, "set GARY_E2E_HOME (or GARY_E2E_TOKEN) to run against a real gary serve");
mkdirSync(SHOTS, { recursive: true });

interface Sample {
  t: number;
  n: number;
  flying: boolean;
  kind: string | null;
  place: string | null;
  state: string | null;
}

async function connect(page: Page) {
  await page.goto("/");
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

/** Count live Quiffs every 50 ms in the page, for `ms`. */
async function startSampling(page: Page, ms: number) {
  await page.evaluate((ms) => {
    const w = window as unknown as { quiffSamples: unknown[] };
    w.quiffSamples = [];
    (window as unknown as { quiffDone: boolean }).quiffDone = false;
    const t0 = performance.now();
    const tick = () => {
      const all = document.querySelectorAll<HTMLElement>('[data-testid="turn-quiff"]');
      const el = all[0];
      w.quiffSamples.push({
        t: Math.round(performance.now() - t0),
        n: all.length,
        flying: el?.dataset.flying === "1",
        kind: el?.dataset.kind ?? null,
        place: el?.dataset.place ?? null,
        state: el?.dataset.state ?? null,
      });
      if (performance.now() - t0 < ms) window.setTimeout(tick, 50);
      else (window as unknown as { quiffDone: boolean }).quiffDone = true;
    };
    tick();
  }, ms);
}

async function samples(page: Page): Promise<Sample[]> {
  // the whole window: reading while it still samples gave a count that depended on timing
  await page.waitForFunction(() => (window as unknown as { quiffDone: boolean }).quiffDone);
  return page.evaluate(() => (window as unknown as { quiffSamples: Sample[] }).quiffSamples);
}

/** The live Quiff's canvas box and the newest user message's box, on screen. */
async function boxes(page: Page) {
  return page.evaluate(() => {
    const live = document.querySelector('[data-testid="turn-quiff"] canvas')!.getBoundingClientRect();
    const users = document.querySelectorAll('[data-testid="user-message"]');
    const user = users[users.length - 1].getBoundingClientRect();
    const answers = document.querySelectorAll('[data-testid="feed"] .m.gary');
    const last = answers[answers.length - 1];
    return {
      live: { top: live.top, bottom: live.bottom, left: live.left },
      user: { bottom: user.bottom },
      inNewest: Boolean(last?.querySelector('[data-testid="turn-quiff"]')),
      lastChild: Boolean(last?.querySelector(".gcol")?.lastElementChild?.querySelector('[data-testid="turn-quiff"]')),
    };
  });
}

test.describe.configure({ mode: "serial" });

test("Quiff waits in the composer, jumps into the transcript, works there, and hops to the next message", async ({ page }) => {
  await connect(page);
  await page.goto("/#/chat");
  await page.getByTestId("new-chat").click();

  // a new chat: the live Quiff is in the agent picker, and nowhere else
  const live = page.getByTestId("turn-quiff");
  await expect(live).toHaveCount(1);
  await expect(live).toHaveAttribute("data-place", "composer");
  await expect(page.locator('.composer [data-testid="turn-quiff"]')).toHaveCount(1);
  await page.locator(".composer").screenshot({ path: join(SHOTS, "qt-new-chat-composer.png") });

  // the first send: it jumps out
  await page.getByLabel("Message").fill("[S:tool] [N:5] Look at the folder.");
  await startSampling(page, 2000);
  await page.getByTestId("send").click();
  await page.waitForTimeout(1200);
  await expect(live).toHaveAttribute("data-place", "transcript");
  await expect(page.locator('.composer [data-testid="turn-quiff"]')).toHaveCount(0);
  await expect(page.getByTestId("agent-dot")).toBeVisible();
  await expect(page.getByTestId("agent-picker")).toBeEnabled();
  const jump = await samples(page);
  expect(jump.length).toBeGreaterThan(25);
  expect(
    jump.filter((s) => s.n !== 1),
    "exactly one live Quiff at every sample",
  ).toEqual([]);
  expect(jump.some((s) => s.flying && s.kind === "jump"), "it flew").toBe(true);
  expect(new Set(jump.filter((s) => s.flying).map((s) => s.state))).toEqual(new Set(["crouch", "air", "land"]));
  const flew = jump.filter((s) => s.flying);
  expect(flew[flew.length - 1].t - flew[0].t, "the jump takes ~0.75 s").toBeGreaterThan(550);
  expect(flew[flew.length - 1].t - flew[0].t).toBeLessThan(1100);

  // it works under the message, with the state and seconds next to it
  let where = await boxes(page);
  expect(where.live.top).toBeGreaterThan(where.user.bottom);
  expect(where.inNewest && where.lastChild).toBe(true);
  await expect(page.getByTestId("turn-label")).toContainText("running a command", { timeout: 10_000 });
  await expect(page.getByTestId("turn-label")).toContainText(/\ds/);
  await expect(live).toBeInViewport();
  // the newest answer's portrait steps aside; there is no portrait Quiff next to the live one
  await expect(page.locator('[data-testid="feed"] .m.gary').last().getByTestId("answer-portrait")).toHaveClass(/tq-quiet/);
  await page.getByTestId("feed").screenshot({ path: join(SHOTS, "qt-working.png") });

  // the turn ends: it stays under that answer
  await expect(live).toHaveAttribute("data-running", "0", { timeout: 30_000 });
  where = await boxes(page);
  expect(where.inNewest && where.lastChild).toBe(true);
  await expect(live).toHaveAttribute("data-state", "idle", { timeout: 10_000 });

  // a second send: a short hop down to the new message
  await page.getByLabel("Message").fill("And once more, briefly.");
  await startSampling(page, 1800);
  await page.getByTestId("send").click();
  await page.waitForTimeout(1100);
  const hop = await samples(page);
  expect(hop.filter((s) => s.n !== 1)).toEqual([]);
  expect(hop.some((s) => s.flying && s.kind === "hop"), "it hopped").toBe(true);
  where = await boxes(page);
  expect(where.live.top).toBeGreaterThan(where.user.bottom);
  expect(where.inNewest).toBe(true);
  // the answer before has its still portrait back
  const portraits = page.locator('[data-testid="feed"] .m.gary [data-testid="answer-portrait"]');
  await expect(portraits.first()).not.toHaveClass(/tq-quiet/);
  await expect(live).toHaveAttribute("data-running", "0", { timeout: 30_000 });
  await page.getByTestId("feed").screenshot({ path: join(SHOTS, "qt-finished.png") });

  // opening the session again: no jump, Quiff is simply under the newest answer
  const url = page.url();
  await page.goto("/#/");
  await expect(page.getByTestId("sessions-table")).toBeVisible();
  await startSampling(page, 1500);
  await page.goto(url);
  await page.waitForTimeout(1500);
  const opened = await samples(page);
  expect(opened.some((s) => s.flying), "no jump when a session opens").toBe(false);
  expect(opened.filter((s) => s.n > 1)).toEqual([]);
  await expect(live).toHaveAttribute("data-place", "transcript");
  expect((await boxes(page)).inNewest).toBe(true);

  // a new chat: Quiff is back in the composer
  await page.getByTestId("new-chat").click();
  await expect(live).toHaveAttribute("data-place", "composer");
  await expect(live).toHaveCount(1);
});

test("Motion at Reduced: no flight, a fade out of the composer and into the transcript", async ({ page }) => {
  await connect(page);
  await page.goto("/#/settings/appearance");
  await page.getByTestId("motion-setting").locator('button[data-value="reduced"]').click();
  await page.goto("/#/chat");
  await page.getByTestId("new-chat").click();
  await expect(page.getByTestId("turn-quiff")).toHaveAttribute("data-place", "composer");
  await page.getByLabel("Message").fill("[S:fast] hi");
  await startSampling(page, 1200);
  await page.getByTestId("send").click();
  await page.waitForTimeout(900);
  const fade = await samples(page);
  expect(fade.filter((s) => s.n !== 1)).toEqual([]);
  const kinds = new Set(fade.filter((s) => s.flying).map((s) => s.kind));
  expect([...kinds]).toEqual(["fade"]);
  expect(fade.some((s) => s.flying && ["crouch", "air", "land"].includes(s.state ?? ""))).toBe(false);
  await expect(page.getByTestId("turn-quiff")).toHaveAttribute("data-place", "transcript");
  await page.goto("/#/settings/appearance");
  await page.getByTestId("motion-setting").locator('button[data-value="full"]').click();
});
