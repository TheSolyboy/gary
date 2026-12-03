/**
 * App round 3 against a throwaway daemon: a session is pinned (a
 * Pinned group on top) and deleted from its row menu (asked in the row, gone from the daemon,
 * the open chat goes to a new one); the rail widens with labels and remembers it; Home's usage
 * card draws this month as weeks of days with a tooltip; the Memory page has a type key.
 *
 *   GARY_E2E_URL / GARY_E2E_HOME   a daemon whose gary.db may be written (two sessions are
 *                                  added straight into it, then pinned and deleted)
 */

import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");

test.skip(!TOKEN || !HOME, "set GARY_E2E_HOME to a Gary home whose gary.db may be written");

async function api<T>(method: string, path: string, body?: unknown): Promise<{ status: number; data: T }> {
  const response = await fetch(URL + path, {
    method,
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await response.text();
  return { status: response.status, data: (text ? JSON.parse(text) : null) as T };
}

/** A session with one message, written into the daemon's database (no model turn). */
function seed(title: string): string {
  const db = new DatabaseSync(join(HOME!, "gary.db"));
  const id = `20991231-0000${Math.floor(Math.random() * 90 + 10)}-e2e${Math.floor(Math.random() * 9)}`;
  const now = Date.now() / 1000;
  db.prepare(
    "INSERT INTO sessions (id, profile, title, model, cwd, created_at, updated_at) VALUES (?, 'default', ?, 'claude/claude-haiku-5-5', '', ?, ?)",
  ).run(id, title, now, now);
  db.prepare("INSERT INTO messages (session_id, role, content, created_at) VALUES (?, 'user', ?, ?)").run(
    id,
    JSON.stringify([{ type: "text", text: title }]),
    now,
  );
  db.close();
  return id;
}

async function connect(page: Page) {
  await page.goto("/");
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

test("sessions: pinned on top, deleted from the row menu after asking in the row", async ({ page }) => {
  const keep = seed("round3 e2e pin me");
  const gone = seed("round3 e2e delete me");
  try {
    await connect(page);
    await page.goto(`/#/chat/${gone}`);
    const pane = page.getByTestId("session-pane");
    const row = (title: string) => pane.getByTestId("session-row").filter({ hasText: title });
    await expect(row("round3 e2e pin me")).toBeVisible();

    // pin from the ⋯ menu: a Pinned group comes first
    await row("round3 e2e pin me").hover();
    await row("round3 e2e pin me").getByTestId("session-more").click();
    await page.getByTestId("session-pin").click();
    const pinned = pane.locator('[data-testid="session-group"][data-group="Pinned"]');
    await expect(pinned).toContainText("round3 e2e pin me");
    await expect(pane.getByTestId("session-group").first()).toHaveAttribute("data-group", "Pinned");
    expect((await api<{ pinned: boolean }>("GET", `/v1/sessions/${keep}`)).data.pinned).toBe(true);
    await pane.screenshot({ path: join(SHOTS, "round3-pinned.png") });

    // right-click the open one: Delete asks in the row, Cancel keeps it
    await row("round3 e2e delete me").click({ button: "right" });
    await page.getByTestId("session-delete").click();
    const ask = pane.getByTestId("session-delete-ask");
    await expect(ask).toContainText("Delete this chat?");
    await ask.getByTestId("session-delete-cancel").click();
    await expect(row("round3 e2e delete me")).toBeVisible();
    // ... and Delete deletes it, and the open chat becomes a new one
    await row("round3 e2e delete me").click({ button: "right" });
    await page.getByTestId("session-delete").click();
    await pane.getByTestId("session-delete-confirm").click();
    await expect(row("round3 e2e delete me")).toHaveCount(0);
    await expect(page).toHaveURL(/#\/chat$/);
    expect((await api("GET", `/v1/sessions/${gone}`)).status).toBe(404);

    // unpin
    await row("round3 e2e pin me").getByTestId("session-more").click({ force: true });
    await expect(page.getByTestId("session-pin")).toHaveText("Unpin");
    await page.getByTestId("session-pin").click();
    await expect(row("round3 e2e pin me")).not.toHaveAttribute("data-pinned", "true");
    await expect(pinned.filter({ hasText: "round3 e2e pin me" })).toHaveCount(0);
    expect((await api<{ pinned: boolean }>("GET", `/v1/sessions/${keep}`)).data.pinned).toBe(false);
  } finally {
    await api("DELETE", `/v1/sessions/${keep}`);
    await api("DELETE", `/v1/sessions/${gone}`);
  }
});

test("sessions: renamed from the row menu, in the row, and the open chat shows it", async ({ page }) => {
  const id = seed("round3 e2e rename me");
  try {
    await connect(page);
    await page.goto(`/#/chat/${id}`);
    const pane = page.getByTestId("session-pane");
    const row = (title: string) => pane.getByTestId("session-row").filter({ hasText: title });
    await row("round3 e2e rename me").click({ button: "right" });
    await page.getByTestId("session-rename-start").click();
    const input = pane.getByTestId("session-rename-input");
    await expect(input).toHaveValue("round3 e2e rename me");
    // Escape keeps the old name
    await input.fill("not this");
    await input.press("Escape");
    await expect(row("round3 e2e rename me")).toBeVisible();
    // Enter saves it
    await row("round3 e2e rename me").click({ button: "right" });
    await page.getByTestId("session-rename-start").click();
    await pane.getByTestId("session-rename-input").fill("round3 e2e  renamed");
    await pane.getByTestId("session-rename-input").press("Enter");
    await expect(row("round3 e2e renamed")).toBeVisible();
    await expect(page.locator("body")).toContainText("round3 e2e renamed");
    expect((await api<{ title: string }>("GET", `/v1/sessions/${id}`)).data.title).toBe("round3 e2e renamed");
    await pane.screenshot({ path: join(SHOTS, "round3-renamed.png") });
  } finally {
    await api("DELETE", `/v1/sessions/${id}`);
  }
});

test("a quote in an answer has a Copy button that copies its text", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const id = seed("round3 e2e quote");
  const db = new DatabaseSync(join(HOME!, "gary.db"));
  db.prepare("INSERT INTO messages (session_id, role, content, created_at) VALUES (?, 'assistant', ?, ?)").run(
    id,
    JSON.stringify([{ type: "text", text: "Send this:\n\n> Hi! First line.\n>\n> Second paragraph." }]),
    Date.now() / 1000,
  );
  db.close();
  try {
    await connect(page);
    await page.goto(`/#/chat/${id}`);
    const button = page.getByTestId("quote-copy");
    await expect(button).toBeVisible();
    await button.click();
    await expect(button).toContainText("Copied");
    const copied = await page.evaluate(() => navigator.clipboard.readText());
    expect(copied).toBe("Hi! First line.\n\nSecond paragraph.");
    await page.locator(".quote").first().screenshot({ path: join(SHOTS, "round3-quote.png") });
  } finally {
    await api("DELETE", `/v1/sessions/${id}`);
  }
});

test("the rail widens with labels, keeps it, and has tooltips when narrow", async ({ page }) => {
  await connect(page);
  const rail = page.getByTestId("rail");
  await expect(rail).not.toHaveClass(/open/);
  expect((await rail.boundingBox())!.width).toBeLessThan(80);
  const toggle = page.getByTestId("rail-toggle");
  await expect(toggle).toHaveAttribute("aria-label", "Expand sidebar");
  await toggle.click();
  await expect(rail).toHaveClass(/open/);
  await expect(toggle).toHaveAttribute("aria-label", "Collapse sidebar");
  await expect.poll(async () => (await rail.boundingBox())!.width).toBeGreaterThan(180);
  for (const label of ["Home", "Chat", "Jobs", "Skills", "Learning", "Memory", "Settings"]) {
    await expect(rail.locator(".rb .rl", { hasText: label }).first()).toBeVisible();
  }
  await page.reload();
  await expect(page.getByTestId("rail")).toHaveClass(/open/);
  await page.getByTestId("rail-toggle").click();
  await expect(page.getByTestId("rail")).not.toHaveClass(/open/);
  // narrow: the label is the tooltip
  await expect(page.locator('.rail button[aria-label="Jobs"]')).toHaveAttribute("data-tip", /^Jobs/);
});

test("usage this month: a strip of small squares, today ringed, a tooltip per day", async ({ page }) => {
  await connect(page);
  const card = page.getByTestId("usage-card");
  await expect(card).toContainText("Usage this month");
  const usage = (await api<{ month: { total_tokens: number }; month_daily: { day: string }[] }>("GET", "/v1/usage?days=1"))
    .data;
  const cells = card.locator(".ucell[data-day]");
  await expect(cells).toHaveCount(usage.month_daily.length);
  await expect(card.locator(".ucell.today")).toHaveCount(1);
  const first = await cells.first().boundingBox();
  expect(Math.abs(first!.width - first!.height)).toBeLessThan(1.5); // square
  // round 4: small squares (8 to 14 px), the 1st to the last left to right, in one or two rows
  expect(first!.width).toBeGreaterThanOrEqual(7.5);
  expect(first!.width).toBeLessThanOrEqual(14.5);
  const second = await cells.nth(1).boundingBox();
  expect(second!.x).toBeGreaterThan(first!.x);
  expect(Math.abs(second!.y - first!.y)).toBeLessThan(1);
  const rows = new Set(
    (await cells.evaluateAll((all) => all.map((c) => Math.round(c.getBoundingClientRect().top)))),
  );
  expect(rows.size).toBeLessThanOrEqual(2);
  await expect(card.getByTestId("usage-month-name")).toHaveText(/^[A-Z][a-z]+$/);
  expect((await card.boundingBox())!.height).toBeLessThan(230);
  const today = card.locator(".ucell.today");
  await today.hover();
  const tip = card.getByTestId("usage-tip");
  await expect(tip).toBeVisible();
  await expect(tip).toHaveText(/^\w{3} \d{1,2} \w{3} · .+ tokens$/);
  await today.focus();
  await expect(tip).toBeVisible();
  await expect(card.locator(".ulegend i")).toHaveCount(5);
  await card.screenshot({ path: join(SHOTS, "round3-usage.png") });
});

test("memory: the picture has a key of types with counts and an age strip", async ({ page }) => {
  await connect(page);
  const status = (await api<{ memory: boolean }>("GET", "/v1/status")).data;
  test.skip(!status.memory, "memory is off on this daemon");
  await page.goto("/#/memory");
  const key = page.getByTestId("memory-key");
  await expect(key).toBeVisible({ timeout: 20_000 });
  const stats = (await api<{ kinds: Record<string, number> }>("GET", "/v1/memory/stats")).data;
  for (const [kind, count] of Object.entries(stats.kinds)) {
    if (count > 0) await expect(key.locator(`[data-type="${kind}"]`)).toBeVisible();
  }
  await expect(key).toContainText("new");
  await expect(key).toContainText("old");
});
