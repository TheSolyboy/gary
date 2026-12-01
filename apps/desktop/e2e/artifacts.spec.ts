/**
 * Artifacts (desktop app UI against a real `gary serve` whose model is scripted, see the fake in
 * the throwaway home): a turn makes an html artifact, its card shows "writing…" while the content
 * streams and then opens the panel by itself; a scripted update shows v2 there and the version
 * picker goes back to v1; the Artifacts page lists it; the full page renames, pins and deletes it.
 * An html artifact that tries to reach the app (parent, cookie, storage, the API) gets nothing.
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
test.describe.configure({ mode: "serial" });

async function connect(page: Page) {
  await page.goto("/");
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

async function newChat(page: Page, text: string) {
  await page.goto("/#/chat");
  await page.getByTestId("new-chat").click();
  await page.getByLabel("Message").fill(text);
  await page.getByTestId("send").click();
}

async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(URL + path, { ...init, headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" } });
  return (await response.json()) as T;
}

test("a turn makes an artifact: card, panel, update, versions, the page and the viewer", async ({ page }) => {
  await connect(page);
  await newChat(page, "[S:art] Make me a focus timer page.");

  // while the content streams the card says so (and there is no second Quiff on it)
  const card = page.getByTestId("artifact-card").first();
  await expect(card).toHaveAttribute("data-state", /writing|running/, { timeout: 15_000 });
  await expect(card.getByTestId("artifact-line")).toContainText("writing");
  await expect(card.locator("canvas")).toHaveCount(0);
  await expect(page.getByTestId("turn-quiff")).toHaveCount(1);

  // made: the card names it, and the panel opened by itself with the page running
  await expect(card).toHaveAttribute("data-state", "ok", { timeout: 20_000 });
  await expect(card).toContainText("Focus timer");
  await expect(card).toContainText("v1");
  const panel = page.getByTestId("artifact-panel");
  await expect(panel).toBeVisible();
  await expect(panel.getByTestId("artifact-title")).toHaveText("Focus timer");
  await expect(panel.getByTestId("artifact-version")).toHaveText("v1 of 1");
  const frame = page.getByTestId("artifact-frame");
  await expect(frame).toHaveAttribute("sandbox", "allow-scripts allow-popups allow-forms");
  const inside = page.frameLocator('[data-testid="artifact-frame"]');
  await expect(inside.locator("#t")).toHaveText("25:00");
  await inside.locator("#go").click();
  await expect(inside.locator("#t")).not.toHaveText("25:00", { timeout: 4_000 }); // its script runs
  await expect(page.getByTestId("live-quiff")).toBeVisible();
  await page.waitForTimeout(400);
  await page.screenshot({ path: join(SHOTS, "01-chat-card-and-panel-html.png") });

  // the code view, then back
  await panel.getByTestId("artifact-code").click();
  await expect(panel.getByTestId("artifact-body")).toHaveAttribute("data-mode", "code");
  await expect(panel.locator(".codeblock")).toContainText("let left = 25 * 60");
  await panel.getByTestId("artifact-preview").click();

  // a scripted update: the open panel switches to v2
  await page.getByLabel("Message").fill("[S:artup] Make it a 5 minute break.");
  await page.getByTestId("send").click();
  await expect(panel.getByTestId("artifact-version")).toHaveText("v2 of 2", { timeout: 20_000 });
  await expect(inside.locator("#t")).toHaveText("05:00");
  await expect(page.getByTestId("artifact-card")).toHaveCount(2);
  await expect(page.getByTestId("artifact-card").nth(1)).toContainText("v2");

  // the version picker goes back to v1
  await panel.getByTestId("artifact-prev").click();
  await expect(panel.getByTestId("artifact-version")).toHaveText("v1 of 2");
  await expect(inside.locator("#t")).toHaveText("25:00");
  await expect(panel.getByTestId("artifact-next")).toBeEnabled();
  await page.waitForTimeout(300);
  await panel.screenshot({ path: join(SHOTS, "04-version-picker.png") });
  await panel.getByTestId("artifact-next").click();
  await expect(panel.getByTestId("artifact-version")).toHaveText("v2 of 2");

  // the divider changes the panel's width, and the width is kept
  const before = (await panel.boundingBox())!.width;
  const divider = (await page.getByTestId("artifact-divider").boundingBox())!;
  await page.mouse.move(divider.x + divider.width / 2, divider.y + divider.height / 2);
  await page.mouse.down();
  await page.mouse.move(divider.x - 120, divider.y + divider.height / 2, { steps: 6 });
  await page.mouse.up();
  const after = (await panel.boundingBox())!.width;
  expect(after).toBeGreaterThan(before + 60);
  const kept = await page.evaluate(() => JSON.parse(localStorage.getItem("gary.prefs") ?? "{}").artifactShare);
  expect(kept).toBeGreaterThan(0.45);

  // close; a click on the card opens it again
  await panel.getByTestId("artifact-close").click();
  await expect(panel).toHaveCount(0);
  await page.getByTestId("artifact-card").first().click();
  await expect(page.getByTestId("artifact-panel").getByTestId("artifact-version")).toHaveText("v1 of 2");

  // the Artifacts page lists it, the rail counts it
  await page.getByTestId("artifact-full").click();
  await expect(page).toHaveURL(/#\/artifacts\/art-/);
  await page.goto("/#/artifacts");
  const tile = page.getByTestId("artifact-tile").filter({ hasText: "Focus timer" }).first();
  await expect(tile).toBeVisible();
  await expect(tile).toContainText("v2");
  await expect(page.getByRole("button", { name: "Artifacts" })).toBeVisible();

  // the viewer: rename, pin, delete with an inline confirm
  await tile.locator(".art-open").click();
  const viewer = page.getByTestId("artifact-page");
  await expect(viewer.getByTestId("artifact-title")).toHaveText("Focus timer");
  await expect(viewer.getByTestId("artifact-open-chat")).toBeVisible();
  await viewer.getByTestId("artifact-rename").click();
  await viewer.getByTestId("artifact-rename-input").fill("Break timer");
  await viewer.getByTestId("artifact-rename-save").click();
  await expect(viewer.getByTestId("artifact-title")).toHaveText("Break timer");
  await viewer.getByTestId("artifact-pin").click();
  await expect(viewer.getByTestId("artifact-pin")).toHaveText(/Unpin/);
  await page.waitForTimeout(400);
  await page.screenshot({ path: join(SHOTS, "06-viewer.png") });
  await page.getByTestId("artifacts-back").click();
  await expect(page.getByTestId("artifacts-pinned").getByTestId("artifact-tile")).toContainText("Break timer");
  await page.getByTestId("artifacts-pinned").getByTestId("artifact-tile").first().locator(".art-open").click();
  await viewer.getByTestId("artifact-delete").click();
  await expect(viewer.getByTestId("artifact-delete-confirm")).toBeVisible();
  await viewer.getByTestId("artifact-delete-yes").click();
  await expect(page).toHaveURL(/#\/artifacts$/);
  await expect(page.getByTestId("artifact-tile").filter({ hasText: "Break timer" })).toHaveCount(0);
});

test("an html artifact can't reach the app: parent, cookie, storage and the API all fail", async ({ page }) => {
  await connect(page);
  await newChat(page, "[S:sandbox] Probe the sandbox.");
  const panel = page.getByTestId("artifact-panel");
  await expect(panel).toBeVisible({ timeout: 20_000 });
  const inside = page.frameLocator('[data-testid="artifact-frame"]');
  await expect(inside.locator("#parent")).toHaveText("parent: blocked");
  await expect(inside.locator("#cookie")).toHaveText(/cookie: (blocked|empty)/);
  await expect(inside.locator("#storage")).toHaveText("storage: blocked");
  await expect(inside.locator("#fetch")).toHaveText(/fetch: (blocked|refused)/, { timeout: 10_000 });
  await panel.screenshot({ path: join(SHOTS, "09-sandbox-probe.png") });
  // and /raw itself says so to any browser that opens it in a tab
  const list = await api<{ artifacts: { title: string; raw: string }[] }>("/v1/artifacts?q=Sandbox");
  const raw = await fetch(URL + list.artifacts[0].raw);
  expect(raw.headers.get("content-security-policy")).toMatch(/^sandbox allow-scripts allow-popups allow-forms;/);
  expect(raw.headers.get("content-security-policy")).not.toContain("allow-same-origin");
});

test("the composer's hint is shown whole or not at all", async ({ page }) => {
  await connect(page);
  await page.goto("/#/chat");
  await page.getByTestId("new-chat").click();
  const hint = page.getByTestId("composer-hint");
  for (const width of [1240, 1000, 1600, 1920]) {
    await page.setViewportSize({ width, height: 780 });
    await page.waitForTimeout(150);
    const seen = await hint.evaluate((el) => {
      const words = el.firstElementChild as HTMLElement;
      return {
        fits: el.getAttribute("data-fits"),
        whole: words.scrollWidth <= el.clientWidth + 0.5,
        visible: getComputedStyle(words).visibility === "visible",
      };
    });
    // shown means it fits whole; when it doesn't fit it is hidden, never cut
    expect(seen.visible, `${width}px`).toBe(seen.whole);
    expect(seen.fits, `${width}px`).toBe(seen.whole ? "1" : "0");
  }
  await page.setViewportSize({ width: 1920, height: 900 });
  await expect(hint).toHaveAttribute("data-fits", "1");
  await expect(hint).toHaveText("Shift+Enter for a new line");
});
