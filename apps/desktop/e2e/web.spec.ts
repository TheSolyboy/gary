/**
 * The web UI that gary serve hands out under `/`, against real daemons, at desktop and phone
 * size (see playwright.web.config.ts). It is the desktop app in a browser, so this goes through
 * what the app does, signed in with the cookie: sign-in with a wrong and a right token, Home,
 * chat (a real turn started from Home and from New chat, an approval approved and one denied,
 * files picked, dropped and pasted, Stop mid-turn, another agent, Ctrl K, the memory flow's dots),
 * Jobs (one edit and one delete through the cookie, to prove the CSRF path), Skills, Memory read
 * only (graph, tooltip or tap, detail, search, filter, and pinch on the phone), editing and
 * deleting on a test bank, Settings, sign-out, and the rate limit on wrong tokens (last, on the
 * phone only, because it locks this address a minute).
 *
 * Chat turns run on the daemon's real model, so its memory must be a THROWAWAY bank: turns
 * retain into it. Keep the model cheap (Haiku).
 *
 *   GARY_E2E_URL / GARY_E2E_HOME          the daemon (chat turns; memory read only)
 *   GARY_E2E_MEM_URL / GARY_E2E_MEM_HOME  a daemon whose bank may be written; its bank must be
 *                                          GARY_E2E_MEM_BANK (default gary-web-test)
 *   GARY_E2E_AGENT                         a second agent in the daemon's config (default seneca)
 *   GARY_E2E_SHOTS                         where the PNGs go
 */

import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { existsSync, mkdirSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME
  ? readFileSync(join(HOME, "serve.token"), "utf8").trim()
  : (process.env.GARY_E2E_TOKEN ?? "");
const MEM_URL = process.env.GARY_E2E_MEM_URL ?? "";
const MEM_HOME = process.env.GARY_E2E_MEM_HOME;
const MEM_TOKEN = MEM_HOME ? readFileSync(join(MEM_HOME, "serve.token"), "utf8").trim() : "";
const MEM_BANK = process.env.GARY_E2E_MEM_BANK ?? "gary-web-test";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots", "web");
const AGENT = process.env.GARY_E2E_AGENT ?? "seneca";

test.skip(!TOKEN, "set GARY_E2E_HOME (or GARY_E2E_TOKEN) to run against a real gary serve");
mkdirSync(SHOTS, { recursive: true });

const phone = (info: TestInfo) => info.project.name === "phone";

async function shot(page: Page, info: TestInfo, name: string) {
  await page.waitForTimeout(500);
  await page.screenshot({ path: join(SHOTS, `${info.project.name}-${name}.png`) });
}

async function api<T>(
  url: string,
  token: string,
  path: string,
  init: RequestInit = {},
): Promise<{ status: number; data: T }> {
  const response = await fetch(url + path, {
    ...init,
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
      ...(init.headers ?? {}),
    },
  });
  const text = await response.text();
  return { status: response.status, data: (text ? JSON.parse(text) : null) as T };
}

async function signIn(page: Page, url = URL, token = TOKEN) {
  await page.goto(url + "/");
  await expect(page.getByTestId("login")).toBeVisible();
  await page.fill("#token", token);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

/** Go to a screen the way a person would: the icon rail, or the bar at the bottom on a phone. */
async function open(page: Page, info: TestInfo, label: string) {
  const bar = page.getByTestId("tabbar");
  if (phone(info)) await bar.getByRole("button", { name: label }).click();
  else await page.locator(".rail").getByRole("button", { name: label, exact: true }).click();
}

/** Where the memories are on the screen; `inside` leaves out the ones under the edges. */
async function points(page: Page, inside = true) {
  const stage = page.getByTestId("constellation");
  const box = (await stage.boundingBox())!;
  const list = await stage.evaluate((el) =>
    (el as unknown as { garyPoints: () => { x: number; y: number; links: number }[] }).garyPoints(),
  );
  // memories behind the camera (3D) come back far off the screen
  const all = list
    .map((p, index) => ({ ...p, index, x: box.x + p.x, y: box.y + p.y }))
    .filter((p) => p.x > box.x - 2000 && p.y > box.y - 2000);
  if (!inside) return all;
  return all
    .filter((p) => p.x > box.x + 30 && p.x < box.x + box.width - 30)
    .filter((p) => p.y > box.y + 40 && p.y < box.y + box.height - 60);
}

const spread = (ps: { x: number }[]) =>
  Math.max(...ps.map((p) => p.x)) - Math.min(...ps.map((p) => p.x));

/** Two fingers moving apart over the middle of the constellation (Chromium touch events). */
async function pinchOut(page: Page) {
  const box = (await page.getByTestId("constellation").boundingBox())!;
  const cx = box.x + box.width / 2;
  const cy = box.y + box.height / 2;
  const cdp = await page.context().newCDPSession(page);
  const touch = (type: "touchStart" | "touchMove" | "touchEnd", d: number) =>
    cdp.send("Input.dispatchTouchEvent", {
      type,
      touchPoints:
        type === "touchEnd"
          ? []
          : [
              { x: cx - d, y: cy, id: 1 },
              { x: cx + d, y: cy, id: 2 },
            ],
    });
  await touch("touchStart", 30);
  for (let d = 40; d <= 130; d += 15) await touch("touchMove", d);
  await touch("touchEnd", 0);
}

test("sign in: a wrong token is refused, the right one gives a cookie and no stored token", async ({
  page,
  context,
}, info) => {
  await page.goto(URL + "/");
  await expect(page.getByTestId("login")).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign in" })).toBeDisabled();
  await shot(page, info, "01-login");
  await page.fill("#token", "not-the-token");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByTestId("login-error")).toContainText("not right");
  await shot(page, info, "02-login-wrong");

  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();

  const cookies = await context.cookies();
  expect(cookies).toHaveLength(1);
  expect(cookies[0].httpOnly).toBe(true);
  expect(cookies[0].sameSite).toBe("Strict");
  expect(cookies[0].value).not.toContain(TOKEN);
  const stored = await page.evaluate(() =>
    JSON.stringify({ ...window.localStorage, ...window.sessionStorage }),
  );
  expect(stored).not.toContain(TOKEN);

  // Home is the app's Home: the prompt, the quick actions and the agent tiles that start a chat
  await expect(page.getByLabel("Ask Gary")).toBeVisible();
  await expect(page.getByText("Check server")).toBeVisible();
  await expect(page.getByTestId("agent-tile").first()).toBeVisible();
  await expect(page.getByTestId("usage-card")).toBeVisible();
  await expect(page.getByTestId("status-card")).toBeVisible();
  if (phone(info)) await expect(page.getByTestId("tabbar")).toBeVisible();
  else await expect(page.getByTestId("tabbar")).toBeHidden();
  await shot(page, info, "03-home");
  // the Memory band under the rest of Home: the same section as in the app, only reading
  await expect(page.getByTestId("home-memory")).toBeVisible();
  await expect(page.getByTestId("home-memory-cloud")).toBeVisible();
  await expect(page.getByTestId("home-memory-time").locator(".hm-col").first()).toBeVisible();
  await page.evaluate(() => {
    const box = document.querySelector(".hscroll")!;
    box.scrollTop = box.scrollHeight;
  });
  await shot(page, info, "03b-home-memory");

  // a reload keeps the session: the cookie, not anything the page stored
  await page.reload();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
});

/** The chat's writes, as the browser sends them: every one carries the CSRF value and the
 * cookie, none the token. */
function watchWrites(page: Page) {
  const writes: { path: string; csrf: boolean; bearer: boolean }[] = [];
  page.on("request", (request) => {
    if (["GET", "HEAD"].includes(request.method())) return;
    const path = new globalThis.URL(request.url()).pathname;
    if (path.startsWith("/v1/web/")) return;
    const headers = request.headers();
    writes.push({
      path: `${request.method()} ${path}`,
      csrf: Boolean(headers["x-gary-csrf"]),
      bearer: "authorization" in headers,
    });
  });
  return writes;
}

/** Send what is in the composer and wait for the answer to finish. */
async function sendAndWait(page: Page, text: string) {
  await page.getByLabel("Message").fill(text);
  await page.getByTestId("send").click();
  await expect(page.getByTestId("stop")).toBeVisible({ timeout: 30_000 }).catch(() => {});
  await expect(page.getByTestId("send")).toBeVisible({ timeout: 120_000 });
}

/** The newest answer's text. */
const lastAnswer = (page: Page) => page.locator('[data-testid="feed"] .m.gary').last();

/** From now on, the most lit pixels on the memory flow's dots canvas, and every word its card's
 * chip showed. */
async function watchDots(page: Page) {
  await page.evaluate(() => {
    const w = window as unknown as { garyDots: number; garyChips: string[]; garyDotsTimer?: number };
    w.garyDots = 0;
    w.garyChips = [];
    window.clearInterval(w.garyDotsTimer);
    w.garyDotsTimer = window.setInterval(() => {
      const chip = document.querySelector('[data-testid="memory-flow-state"]')?.textContent ?? "";
      if (chip && w.garyChips[w.garyChips.length - 1] !== chip) w.garyChips.push(chip);
      const canvas = document.querySelector<HTMLCanvasElement>('[data-testid="memory-flow-fx"]');
      if (!canvas || !canvas.width) return;
      const data = canvas.getContext("2d")!.getImageData(0, 0, canvas.width, canvas.height).data;
      let lit = 0;
      for (let i = 3; i < data.length; i += 4 * 7) if (data[i] > 24) lit++;
      w.garyDots = Math.max(w.garyDots, lit);
    }, 60);
  });
  return () =>
    page.evaluate(() => {
      const w = window as unknown as { garyDots: number; garyChips: string[] };
      return { dots: w.garyDots, chips: w.garyChips };
    });
}

test("chat from Home: a real turn streams, with the memory flow, through the cookie", async ({
  page,
}, info) => {
  const writes = watchWrites(page);
  await signIn(page);
  if (phone(info)) {
    // the phone: Chat from the bottom bar, New chat from the top bar
    await open(page, info, "Chat");
    await page.getByTestId("new-chat-top").click();
    await expect(page).toHaveURL(/#\/chat$/);
    await expect(page.getByTestId("session-pane")).toBeHidden();
    await page.getByLabel("Message").fill("Reply with exactly these words: web chat ok");
    await page.getByTestId("send").click();
  } else {
    // the desktop: Home's prompt starts the chat
    await page.getByLabel("Ask Gary").fill("Reply with exactly these words: web chat ok");
    const dots = await (async () => {
      await page.getByRole("button", { name: "Send" }).first().click();
      await expect(page).toHaveURL(/#\/chat\/.+/);
      await expect(page.getByTestId("memory-card")).toBeVisible();
      return watchDots(page);
    })();
    await expect(page.getByTestId("stop")).toBeVisible({ timeout: 30_000 });
    await shot(page, info, "05-chat-mid-turn");
    await expect(page.getByTestId("send")).toBeVisible({ timeout: 120_000 });
    // the recalled memories lit up and flew as dots (to the live Quiff under the answer), then the save
    await expect
      .poll(async () => (await dots()).chips.join(" | "), { timeout: 30_000 })
      .toMatch(/\d+ hits?/);
    await expect.poll(async () => (await dots()).dots, { timeout: 15_000 }).toBeGreaterThan(0);
  }
  await expect(page).toHaveURL(/#\/chat\/.+/);
  await expect(page.getByTestId("send")).toBeVisible({ timeout: 120_000 });
  await expect(lastAnswer(page)).toContainText(/web chat ok/i);
  await expect(page.getByTestId("chat-title")).not.toHaveText("New session");
  await shot(page, info, "05b-chat-done");

  // the session is in the list beside the chat (on the phone: over it, from the top bar)
  const id = decodeURIComponent(page.url().split("#/chat/")[1]);
  if (phone(info)) {
    await page.getByTestId("sessions-toggle").click();
    await expect(page.getByTestId("session-pane")).toBeVisible();
    await expect(page.getByTestId("sessions-scrim")).toHaveCSS("pointer-events", "auto");
    await shot(page, info, "05c-chat-sessions");
    await page.getByTestId("session-pane").locator(".srow.sel").click();
    await expect(page.getByTestId("session-pane")).toBeHidden();
    await expect(page.getByTestId("feed")).toBeVisible();
  } else {
    await expect(page.getByTestId("session-pane").locator(".srow.sel")).toBeVisible();
  }
  // an old link to the read-only view opens the chat
  await page.goto(`${URL}/#/sessions/${encodeURIComponent(id)}`);
  await expect(page).toHaveURL(new RegExp(`#/chat/${id}$`));
  await expect(lastAnswer(page)).toContainText(/web chat ok/i);

  expect(writes.length).toBeGreaterThan(1);
  for (const write of writes) expect(write, write.path).toMatchObject({ csrf: true, bearer: false });
  expect(writes.map((w) => w.path)).toContain(`POST /v1/sessions/${id}/turns`);
});

test("chat: an approval approved and one denied", async ({ page }, info) => {
  test.skip(phone(info), "turns cost model calls: once, at desktop size");
  const scratch = mkdtempSync(join(tmpdir(), "gary-web-approve-"));
  const yes = join(scratch, "approve-me");
  const no = join(scratch, "deny-me");
  mkdirSync(yes);
  mkdirSync(no);
  await signIn(page);
  await page.goto(`${URL}/#/chat`);
  const ask = (dir: string) =>
    `Use the terminal tool to run exactly this command, once, and nothing else: rm -rf ${dir}`;

  await page.getByLabel("Message").fill(ask(yes));
  await page.getByTestId("send").click();
  const card = page.getByTestId("approval");
  await expect(card).toBeVisible({ timeout: 60_000 });
  await expect(card).toContainText("Approve this command?");
  await shot(page, info, "06-chat-approval");
  await card.getByTestId("approve").click({ delay: 1600 }); // hold to approve
  await expect(page.getByTestId("send")).toBeVisible({ timeout: 120_000 });
  expect(existsSync(yes)).toBe(false);

  await page.getByLabel("Message").fill(ask(no));
  await page.getByTestId("send").click();
  await expect(card).toBeVisible({ timeout: 60_000 });
  await card.getByTestId("deny").click();
  await expect(page.getByTestId("send")).toBeVisible({ timeout: 120_000 });
  await expect(page.locator('[data-testid="tool-row"][data-status="denied"]').first()).toBeAttached();
  expect(existsSync(no)).toBe(true);
  await shot(page, info, "06b-chat-denied");
});

test("chat: files picked, dropped and pasted, then Stop mid-turn", async ({ page }, info) => {
  test.skip(phone(info), "turns cost model calls: once, at desktop size");
  const writes = watchWrites(page);
  await signIn(page);
  await page.goto(`${URL}/#/chat`);
  // picked
  await page.getByTestId("file-input").setInputFiles({
    name: "picked.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("The first codeword is PERIWINKLE.\n"),
  });
  // dropped on the chat
  const drop = await page.evaluateHandle(() => {
    const data = new DataTransfer();
    data.items.add(new File(["The second codeword is MARIGOLD.\n"], "dropped.txt", { type: "text/plain" }));
    return data;
  });
  await page.locator("section.chat").dispatchEvent("dragenter", { dataTransfer: drop });
  await expect(page.getByTestId("dropzone")).toBeVisible();
  await page.locator("section.chat").dispatchEvent("drop", { dataTransfer: drop });
  await expect(page.getByTestId("dropzone")).toHaveCount(0);
  // pasted into the composer
  await page.getByLabel("Message").evaluate((box) => {
    const data = new DataTransfer();
    data.items.add(new File(["The third codeword is SAFFRON.\n"], "pasted.txt", { type: "text/plain" }));
    box.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true }));
  });
  const pending = page.getByTestId("pending-attachment");
  await expect(pending).toHaveCount(3);
  await expect(page.getByTestId("send")).toBeEnabled();
  await shot(page, info, "07-chat-attachments");
  expect(writes.filter((w) => w.path === "POST /v1/uploads")).toHaveLength(3);

  await sendAndWait(
    page,
    "Read the three attached files and reply with their three codewords in capitals, nothing else.",
  );
  for (const word of ["PERIWINKLE", "MARIGOLD", "SAFFRON"]) {
    await expect(lastAnswer(page)).toContainText(word);
  }

  // Stop: a command that would run half a minute
  await page.getByLabel("Message").fill(
    "Use the terminal tool to run this command once: sleep 40 && echo finished. Then say done.",
  );
  await page.getByTestId("send").click();
  await expect(page.locator('[data-testid="tool-row"][data-status="running"]')).toBeVisible({
    timeout: 60_000,
  });
  await shot(page, info, "08-chat-before-stop");
  const started = Date.now();
  await page.getByTestId("stop").click();
  await expect(page.getByTestId("send")).toBeVisible({ timeout: 20_000 });
  expect(Date.now() - started).toBeLessThan(20_000);
  await expect(lastAnswer(page)).toContainText(/interrupted/i);
  await shot(page, info, "08b-chat-stopped");
  for (const write of writes) expect(write, write.path).toMatchObject({ csrf: true, bearer: false });
  expect(writes.map((w) => w.path).some((p) => p.endsWith("/interrupt"))).toBe(true);
});

test("chat: another agent, model and effort, and Ctrl K", async ({ page }, info) => {
  test.skip(phone(info), "turns cost model calls: once, at desktop size");
  await signIn(page);
  // Ctrl K (or the top bar's search button): New chat
  await page.getByLabel("Ask Gary").focus();
  await page.keyboard.press("Control+k");
  if (!(await page.getByTestId("palette").isVisible())) {
    await page.getByRole("button", { name: "Go to" }).click();
  }
  await expect(page.getByTestId("palette")).toBeVisible();
  await page.getByRole("textbox", { name: "Go to" }).fill("New chat");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#\/chat$/);

  // the agent picker in the composer
  await page.getByTestId("agent-picker").click();
  await page.locator(".pop").getByRole("button", { name: new RegExp(AGENT, "i") }).first().click();
  await expect(page.getByTestId("chat-agent")).toBeVisible();
  const name = (await page.getByTestId("chat-agent").innerText()).trim();
  // effort for the new chat
  await page.getByTestId("effort-picker").click();
  await page.locator(".pop").getByRole("button", { name: /^low/i }).first().click();
  await expect(page.getByTestId("effort-picker")).toHaveText(/low/i);
  await shot(page, info, "09-chat-agent");
  await sendAndWait(page, "Reply with exactly these words: agent switch ok");
  await expect(lastAnswer(page)).toContainText(/agent switch ok/i);
  await expect(page.getByTestId("chat-agent")).toHaveText(name);
  const row = page.getByTestId("session-pane").locator(".srow.sel");
  await expect(row.getByTestId("session-agent")).toHaveText(name);
  const id = decodeURIComponent(page.url().split("#/chat/")[1]);
  const session = await api<{ agent: string; effort: string | null }>(URL, TOKEN, `/v1/sessions/${id}`);
  expect(session.data.agent).toBe(AGENT);
  expect(session.data.effort).toBe("low");
  await shot(page, info, "09b-chat-agent-done");
});

test("jobs: listed, and changed and deleted through the cookie", async ({ page }, info) => {
  // A job that only fires on 1 January at 07:00, made over the API, changed in the page.
  const name = `Web check ${info.project.name} ${Date.now() % 100000}`;
  const made = await api<{ id: string }>(URL, TOKEN, "/v1/jobs", {
    method: "POST",
    body: JSON.stringify({ name, schedule: "0 7 1 1 *", prompt: "Reply with: web ok." }),
  });
  expect(made.status).toBe(201);
  const writes: string[] = [];
  page.on("request", (request) => {
    if (!["GET", "HEAD"].includes(request.method()) && !request.url().includes("/v1/web/")) {
      writes.push(`${request.method()} ${new globalThis.URL(request.url()).pathname}`);
    }
  });
  try {
    await signIn(page);
    await open(page, info, "Jobs");
    const row = page.getByTestId("jobs-table").locator(".tr", { hasText: name });
    await expect(row).toBeVisible();
    await row.click();
    await expect(page.getByTestId("job-card")).toContainText(name);
    await shot(page, info, "06-jobs");

    await page.getByTestId("job-card").getByRole("button", { name: "Pause" }).click();
    await expect(row).toContainText("paused");
    const job = await api<{ enabled: boolean }>(URL, TOKEN, `/v1/jobs/${made.data.id}`);
    expect(job.data.enabled).toBe(false);

    await page.getByTestId("delete-job").click();
    await page.getByTestId("job-delete-confirm").click();
    await expect(page.getByTestId("jobs-table").locator(".tr", { hasText: name })).toHaveCount(0);
    expect((await api(URL, TOKEN, `/v1/jobs/${made.data.id}`)).status).toBe(404);
    expect(writes).toEqual([
      `PATCH /v1/jobs/${made.data.id}`,
      `DELETE /v1/jobs/${made.data.id}`,
    ]);
  } finally {
    await api(URL, TOKEN, `/v1/jobs/${made.data.id}`, { method: "DELETE" });
  }
});

test("skills: the list and a rendered SKILL.md", async ({ page }, info) => {
  await signIn(page);
  await open(page, info, "Skills");
  const list = page.getByTestId("skills-list");
  await expect(list.locator(".skrow").first()).toBeVisible();
  const second = list.locator(".skrow").nth(1);
  const name = await second.locator("b").innerText();
  await second.click();
  await expect(page.getByTestId("skill-detail").locator("h1").first()).toHaveText(name);
  await expect(page.getByTestId("skill-detail").locator(".md")).not.toBeEmpty();
  await shot(page, info, "07-skills");
});

test("memory: graph, tooltip or tap, detail, search and filter (read only)", async ({
  page,
}, info) => {
  const stats = (
    await api<{ total: number; kinds: Record<string, number> }>(URL, TOKEN, "/v1/memory/stats")
  ).data;
  test.skip(!stats?.total, "the desk daemon's memory is empty or off");
  const writes: string[] = [];
  page.on("request", (request) => {
    if (["PATCH", "DELETE", "PUT"].includes(request.method())) writes.push(request.url());
  });

  await signIn(page);
  await open(page, info, "Memory");
  const legend = page.getByTestId("memory-legend");
  // chat turns may add memories to the bank while this runs
  await expect(legend).toContainText(/\d+ memories/);
  const shown = Number(((await legend.textContent()) ?? "").match(/(\d+)\s*memories/)?.[1]);
  expect(shown).toBeGreaterThanOrEqual(Math.min(stats.total, 500));
  await page.waitForTimeout(2400); // the 3D view unfolds and settles
  await shot(page, info, "08-memory");

  const all = await points(page);
  const hub = all.reduce((a, b) => (b.links > a.links ? b : a));
  const detail = page.getByTestId("memory-detail");
  if (phone(info)) {
    // two fingers pinch the cloud bigger, one finger taps a memory open in a sheet
    const before = spread(await points(page, false));
    await pinchOut(page);
    await page.waitForTimeout(400);
    expect(spread(await points(page, false))).toBeGreaterThan(before * 1.3);
    await page.getByRole("button", { name: "Reset view" }).click();
    await page.waitForTimeout(1400);
    const again = await points(page);
    const target = again.reduce((a, b) => (b.links > a.links ? b : a));
    await page.touchscreen.tap(target.x, target.y);
    await expect(detail).toBeVisible();
    await expect(detail).toBeInViewport();
    await shot(page, info, "09-memory-detail");
    await detail.getByRole("button", { name: /close/i }).first().click();
    await expect(detail).toHaveCount(0);
  } else {
    await page.mouse.move(hub.x, hub.y);
    const tip = page.getByTestId("memory-tooltip");
    await expect(tip).toHaveCSS("opacity", "1");
    await expect(tip).toContainText("click to open");
    await shot(page, info, "09-memory-tooltip");
    await page.mouse.click(hub.x, hub.y);
    await expect(detail).toBeVisible();
    await expect(page.getByTestId("memory-links")).toContainText(
      /semantic|temporal|entity|causal/i,
    );
    await page.mouse.move(5, 300);
    await shot(page, info, "10-memory-detail");
    await page.keyboard.press("Escape");
  }

  const word = process.env.GARY_E2E_MEMORY_WORD ?? "Benny";
  await page.getByLabel("Search memories").fill(word);
  const matches = page.getByTestId("memory-matches");
  await expect(matches.locator(".mrow").first()).toBeVisible();
  await expect(legend).toContainText("match");
  await shot(page, info, "11-memory-search");
  await page.getByLabel("Search memories").fill("");

  await page.getByRole("tab", { name: "World" }).click();
  await expect(legend).toContainText(/\d+ /);
  const worlds = Number(((await legend.textContent()) ?? "").match(/(\d+)/)?.[1]);
  expect(worlds).toBeGreaterThanOrEqual(Math.min(stats.kinds.world, 500));
  expect(worlds).toBeLessThanOrEqual(shown);
  expect(writes).toEqual([]);
});

test("memory: edit and delete on the test bank", async ({ page }, info) => {
  test.skip(!MEM_URL || !MEM_TOKEN, "set GARY_E2E_MEM_URL and GARY_E2E_MEM_HOME");
  const stats = (await api<{ bank: string }>(MEM_URL, MEM_TOKEN, "/v1/memory/stats")).data;
  // Never write to a bank that is not the named test bank.
  expect(stats.bank).toBe(MEM_BANK);
  expect(["gary", "hermes"]).not.toContain(stats.bank);
  const listed = (
    await api<{ items: { id: string; text: string }[] }>(
      MEM_URL,
      MEM_TOKEN,
      "/v1/memory/memories?limit=100&type=world",
    )
  ).data.items.filter((m) => !m.text.includes("edited in the web e2e"));
  const target = listed[phone(info) ? 1 : 0] ?? listed[0];
  expect(target).toBeTruthy();

  await signIn(page, MEM_URL, MEM_TOKEN);
  await open(page, info, "Memory");
  await expect(page.getByTestId("memory-legend")).toBeVisible();
  await page.getByLabel("Search memories").fill(target.text.split(" ").slice(0, 4).join(" "));
  const matches = page.getByTestId("memory-matches");
  await matches.locator(".mrow", { hasText: "world" }).first().click();
  const detail = page.getByTestId("memory-detail");
  await expect(detail).toBeVisible();
  const id = (await detail.locator(".msec.meta b.mono").last().getAttribute("title"))!;

  await page.getByTestId("memory-edit-button").click();
  const box = page.getByLabel("Memory text");
  const edited = `${(await box.inputValue()).split(" | ")[0]} (edited in the web e2e)`;
  await box.fill(edited);
  await shot(page, info, "12-memory-edit");
  await page.getByTestId("memory-save").click();
  await expect(page.getByTestId("memory-text")).toContainText("edited in the web e2e", {
    timeout: 30_000,
  });
  const after = await api<{ text: string }>(MEM_URL, MEM_TOKEN, `/v1/memory/memories/${id}`);
  expect(after.data.text).toBe(edited);

  await page.getByTestId("memory-delete").click();
  await expect(page.getByTestId("memory-confirm")).toBeVisible();
  await shot(page, info, "13-memory-delete-confirm");
  await page.getByTestId("memory-delete-confirm").click();
  await expect(detail).toHaveCount(0);
  const archived = await api<{ state: string }>(MEM_URL, MEM_TOKEN, `/v1/memory/memories/${id}`);
  expect(archived.data.state).toBe("invalidated");
});

test("settings, then sign out ends the session", async ({ page, context }, info) => {
  await signIn(page);
  await open(page, info, "Settings");
  await page.getByTestId("settings-nav-connection").click();
  const signedIn = page.getByTestId("settings-connection");
  await expect(signedIn).toContainText("Signed in");
  await expect(page.getByTestId("settings-link")).toContainText("session cookie");
  await shot(page, info, "14-settings");

  const cookie = (await context.cookies())[0];
  await page.getByTestId("sign-out").click();
  await expect(page.getByTestId("login")).toBeVisible();
  await expect(page.getByTestId("login")).toContainText("Signed out");
  expect(await context.cookies()).toHaveLength(0);
  // the old cookie is dead on the server too, not only gone from the browser
  const replay = await fetch(`${URL}/v1/status`, {
    headers: { Cookie: `${cookie.name}=${cookie.value}` },
  });
  expect(replay.status).toBe(401);
  await shot(page, info, "15-signed-out");
});

test("wrong tokens are rate-limited", async ({ page }, info) => {
  // Locks this address out of signing in for a minute, so it runs once, as the very last test.
  test.skip(!phone(info), "runs once, on the phone, at the end");
  await page.goto(URL + "/");
  const button = page.getByRole("button", { name: /Sign in|Wait/ });
  for (let i = 0; i < 6; i++) {
    await page.fill("#token", `wrong-${i}`);
    await button.click();
    await expect(page.getByTestId("login-error")).toBeVisible();
    if (await page.getByText("Too many wrong tokens").count()) break;
  }
  await expect(page.getByTestId("login-error")).toContainText("Too many wrong tokens");
  await expect(button).toContainText(/Wait \d+ s/);
  await expect(button).toBeDisabled();
  await shot(page, info, "16-rate-limited");
});
