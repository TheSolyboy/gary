// Every screen of the app, standing still, at 1440x900 and 390x844: the proof that the default
// theme looks exactly as it did before themes, and the pictures to look at in each theme.
//
//   node e2e/shoot-themes.mjs <outdir> [only ...]
//   GARY_E2E_URL / GARY_E2E_HOME   a throwaway daemon whose gary.db may be written (the chats are
//                                  seeded straight into it, no model turn)
//   GARY_SHOOT_THEME               a theme id to make active first (put back to gary at the end)
//
// The app is the build on vite preview (port 1420); the web sign-in is the daemon's own page.
// What the daemon cannot have without a model or a memory engine (memory, usage, jobs, skills,
// learning, vault, artifacts, the computer) is answered from the website demo's recorded data
// (demo/public/demo-data.json); one chat waits at an approval through a stream made in the page.
// Motion is Reduced and the clock is frozen, so two runs give the same pictures (diff-shots.mjs).
import { chromium } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";

const out = process.argv[2];
if (!out) throw new Error("usage: node e2e/shoot-themes.mjs <outdir> [only ...]");
const only = new Set(process.argv.slice(3));
mkdirSync(out, { recursive: true });
const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
if (!HOME) throw new Error("set GARY_E2E_HOME");
const TOKEN = readFileSync(join(HOME, "serve.token"), "utf8").trim();
const APP = process.env.GARY_E2E_APP ?? "http://127.0.0.1:1420/";
const THEME = process.env.GARY_SHOOT_THEME ?? "";

const demo = JSON.parse(readFileSync(join(import.meta.dirname, "../demo/public/demo-data.json"), "utf8"));
const fixtures = demo.fixtures;
/** Requests answered from the demo's recording, by path. */
const RECORDED = /^\/v1\/(memory|usage|jobs|skills|learning|vault|artifacts|computer|status|trust)\b|^\/v1\/sessions\/[^/]+\/memory$/;
/** The frozen clock: an hour after the newest recorded chat. */
const NOW = new Date("2026-12-01T14:30:00Z");
const SIZES = {
  wide: { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 },
  phone: { viewport: { width: 390, height: 844 }, deviceScaleFactor: 1, isMobile: true, hasTouch: true },
};

// --- the seeded chats ---------------------------------------------------------------------------

const CHAT = "20261201-143000-them";
const t0 = NOW.getTime() / 1000 - 600;
const text = (s) => [{ type: "text", text: s }];
const CHAT_MESSAGES = [
  ["user", text("Why is the nightly backup slow? Check the folder sizes.")],
  [
    "assistant",
    [
      { type: "text", text: "Let me look at what is in the backup folder." },
      { type: "tool_use", id: "call_du", name: "terminal", input: { command: "du -sh /srv/backup/*" }, summary: "du -sh /srv/backup/*" },
    ],
  ],
  ["user", [{ type: "tool_result", tool_use_id: "call_du", content: "4.1G\t/srv/backup/photos\n812M\t/srv/backup/build-old\n96M\t/srv/backup/notes" }]],
  [
    "assistant",
    text(
      "The **photos** are most of it, and `build-old` is an old build nobody uses.\n\n" +
        "```bash\n# skip the old build from tonight on\nrsync -a --delete --exclude build-old /srv/backup/ nas:/backup/\n```\n\n" +
        "| Folder | Size |\n|---|---|\n| photos | 4.1 GB |\n| build-old | 812 MB |\n| notes | 96 MB |\n\n" +
        "Want me to delete `build-old` as well?",
    ),
  ],
  ["user", text("Yes, delete build-old.")],
];
/** The running turn after the last message: what the stream made in the page sends. */
const CHAT_EVENTS = [
  { type: "text_delta", text: "Deleting it now." },
  { type: "tool_started", id: "call_rm", name: "terminal", summary: "rm -rf /srv/backup/build-old" },
  {
    type: "approval_needed",
    id: "call_rm",
    name: "terminal",
    summary: "rm -rf /srv/backup/build-old",
    reason: "deletes files recursively",
  },
];

function seed() {
  const db = new DatabaseSync(join(HOME, "gary.db"));
  const put = (id, profile, title, model, created, updated, messages) => {
    db.prepare("DELETE FROM messages WHERE session_id = ?").run(id);
    db.prepare("DELETE FROM sessions WHERE id = ?").run(id);
    db.prepare(
      "INSERT INTO sessions (id, profile, title, model, cwd, created_at, updated_at) VALUES (?, ?, ?, ?, '/home/alex', ?, ?)",
    ).run(id, profile, title, model, created, updated);
    messages.forEach(([role, content], i) =>
      db
        .prepare("INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)")
        .run(id, role, JSON.stringify(content), created + i),
    );
  };
  // the recorded chats, so the lists look lived in
  const list = JSON.parse(fixtures["GET /v1/sessions?limit=30"].text).sessions;
  for (const s of list) {
    const detail = fixtures[`GET /v1/sessions/${s.id}?messages=1`];
    const messages = detail ? JSON.parse(detail.text).messages.map((m) => [m.role, m.content]) : [["user", text(s.title)]];
    put(s.id, s.agent === "gary" ? "default" : s.agent, s.title, s.model, s.created_at, s.updated_at, messages);
  }
  put(CHAT, "default", "Why is the nightly backup slow?", "claude/claude-haiku-5-5", t0, t0 + 60, CHAT_MESSAGES);
  db.close();
}

// --- the browser --------------------------------------------------------------------------------

const api = async (method, path, body) => {
  const r = await fetch(URL + path, {
    method,
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return r.json();
};

const browser = await chromium.launch({
  args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--font-render-hinting=none"],
});

/** A page of the app (or the web UI), standing still, signed in unless `signedIn` is false.
 * `stored`: the theme the app kept last time (localStorage "gary.theme"), for the signed-out
 * screens. */
async function open(size, { signedIn = true, base = APP, stored = null } = {}) {
  const context = await browser.newContext({ colorScheme: "dark", timezoneId: "Europe/Oslo", locale: "en-GB", ...SIZES[size] });
  const page = await context.newPage();
  page.on("pageerror", (e) => console.log("pageerror:", e.message));
  await page.clock.setFixedTime(NOW);
  await page.addInitScript(
    ([url, token, signedIn, chat, events, stored]) => {
      if (window !== window.top) return; // an artifact's frame
      if (stored) localStorage.setItem("gary.theme", stored);
      localStorage.setItem("gary.motion", "reduced");
      localStorage.setItem("gary.memoryView", "flat");
      if (signedIn) {
        localStorage.setItem("gary.url", url);
        sessionStorage.setItem("gary.token", token);
      }
      // the chat's running turn: a stream that sends the events and then stays open
      const real = window.fetch.bind(window);
      window.fetch = (input, init) => {
        const href = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
        if (!href.includes(`/v1/sessions/${chat}/events`)) return real(input, init);
        const body = events.map((e, i) => `id: ${i + 1}\nevent: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`).join("");
        const stream = new ReadableStream({
          start(controller) {
            controller.enqueue(new TextEncoder().encode(body));
          },
        });
        return Promise.resolve(new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } }));
      };
    },
    [URL, TOKEN, signedIn, CHAT, CHAT_EVENTS, stored],
  );
  await page.route(`${URL}/v1/**`, async (route) => {
    const request = route.request();
    const where = new globalThis.URL(request.url());
    // an artifact's own page, from the demo's recording
    const raw = /^\/v1\/artifacts\/([^/]+)\/raw$/.exec(where.pathname);
    if (raw) {
      const file = demo.raws[raw[1]] ?? Object.values(demo.raws)[0];
      const body = readFileSync(join(import.meta.dirname, "../demo/public", file), "utf8");
      return route.fulfill({ status: 200, contentType: "text/html", body });
    }
    const key = `${request.method()} ${where.pathname}${where.search}`;
    if (request.method() === "GET" && RECORDED.test(where.pathname)) {
      const hit = fixtures[key];
      if (hit?.text !== undefined) {
        return route.fulfill({ status: hit.status, contentType: hit.type, body: hit.text });
      }
      if (process.env.GARY_SHOOT_DEBUG) console.log("not recorded:", key);
    }
    if (request.method() === "GET" && where.pathname === `/v1/sessions/${CHAT}`) {
      // the seeded chat says its turn is still running
      const response = await route.fetch();
      const body = await response.json();
      return route.fulfill({ response, json: { ...body, running: true } });
    }
    return route.continue();
  });
  await page.goto(base);
  return { page, context };
}

async function settle(page, ms = 1200) {
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(ms);
}

const shot = async (page, name, size) => {
  await page.mouse.move(-10, -10); // no hover left over from a click
  await settle(page);
  await page.screenshot({ path: join(out, `${name}.${size}.png`), animations: "disabled", caret: "hide" });
  console.log("shot", `${name}.${size}`);
};

/** The screens: name -> what to do on a signed-in page before the picture. */
const SETTINGS = [
  "general", "features", "agents", "providers", "memory", "learning", "tools", "channels",
  "security", "trust-log", "appearance", "keys", "connection", "updates", "about", "voice",
];
const SCREENS = {
  home: async (page) => {
    await page.goto(`${APP}#/`);
    await page.getByTestId("sessions-table").first().waitFor({ state: "attached" });
    await settle(page, 2500);
  },
  chat: async (page) => {
    await page.goto(`${APP}#/chat/${CHAT}`);
    await page.getByTestId("approve").first().waitFor({ timeout: 20000 });
  },
  sessions: async (page, size) => {
    await page.goto(`${APP}#/chat`);
    await page.getByTestId("send").waitFor();
    await page.waitForTimeout(800);
    if (size === "phone" && !(await page.getByTestId("session-row").first().isVisible())) {
      await page.getByTestId("sessions-toggle").click();
    }
    await page.getByTestId("session-row").first().waitFor();
  },
  menu: async (page, size) => {
    await page.goto(`${APP}#/chat/20261201-141941-762e`);
    if (size === "phone") await page.getByTestId("sessions-toggle").click();
    const row = page.getByTestId("session-row").filter({ hasText: "Lisbon" }).first();
    await row.waitFor();
    await row.click({ button: "right" });
    await page.getByTestId("session-menu").waitFor();
  },
  palette: async (page) => {
    await page.goto(`${APP}#/`);
    await page.getByTestId("sessions-table").first().waitFor({ state: "attached" });
    await page.keyboard.press("Control+k");
    await page.getByTestId("palette").waitFor();
    await page.waitForTimeout(600);
  },
  memory: async (page) => {
    await page.goto(`${APP}#/memory`);
    await page.locator('[data-testid="constellation"], [data-testid="memory-error"]').first().waitFor({ timeout: 30000 });
    await settle(page, 3000);
  },
  jobs: async (page) => {
    await page.goto(`${APP}#/jobs`);
    await settle(page, 1500);
  },
  skills: async (page) => {
    await page.goto(`${APP}#/skills`);
    await settle(page, 1500);
  },
  learning: async (page) => {
    await page.goto(`${APP}#/learning`);
    await settle(page, 1500);
  },
  vault: async (page) => {
    await page.goto(`${APP}#/vault`);
    await settle(page, 1500);
  },
  artifacts: async (page) => {
    await page.goto(`${APP}#/artifacts`);
    await settle(page, 1500);
  },
  computer: async (page) => {
    await page.goto(`${APP}#/computer`);
    await settle(page, 1500);
  },
  // the keyboard's focus ring, on Home's first buttons
  focus: async (page) => {
    await page.goto(`${APP}#/`);
    await page.getByTestId("sessions-table").first().waitFor({ state: "attached" });
    await page.evaluate(() => document.activeElement?.blur?.());
    for (let i = 0; i < 4; i++) await page.keyboard.press("Tab");
    await page.waitForTimeout(300);
  },
  // new with themes (not in the baseline from before them)
  themes: async (page) => {
    await page.goto(`${APP}#/themes`);
    await page.locator('[data-testid="market-card"], [data-testid="market-off"], [data-testid="market-error"]').first().waitFor({ timeout: 20000 });
    await settle(page, 1500);
  },
  ...Object.fromEntries(
    SETTINGS.map((section) => [
      `settings-${section}`,
      async (page) => {
        await page.goto(`${APP}#/settings/${section}`);
        await settle(page, 1200);
      },
    ]),
  ),
};

seed();
if (THEME) await api("PUT", "/v1/themes/active", { id: THEME });
try {
  for (const size of Object.keys(SIZES)) {
    // signed out: the app's Connect screen and the web UI's sign-in
    if (!only.size || only.has("connect")) {
      const { page, context } = await open(size, { signedIn: false });
      await page.locator("#url").waitFor();
      await shot(page, "connect", size);
      await context.close();
    }
    if (!only.size || only.has("signin")) {
      const { page, context } = await open(size, { signedIn: false, base: `${URL}/` });
      await page.locator('input[type="password"], #token').first().waitFor();
      await shot(page, "signin", size);
      await context.close();
    }
    const { page, context } = await open(size);
    await page.getByTestId("sessions-table").first().waitFor({ state: "attached", timeout: 20000 });
    if (THEME && (!only.size || only.has("stored"))) {
      // the signed-out screens wear the theme the app kept from last time
      await settle(page, 800);
      const stored = await page.evaluate(() => localStorage.getItem("gary.theme"));
      for (const [name, base, ready] of [
        ["connect-stored", APP, "#url"],
        ["signin-stored", `${URL}/`, 'input[type="password"], #token'],
      ]) {
        const other = await open(size, { signedIn: false, base, stored });
        await other.page.locator(ready).first().waitFor();
        await shot(other.page, name, size);
        await other.context.close();
      }
    }
    for (const [name, go] of Object.entries(SCREENS)) {
      if (only.size && !only.has(name)) continue;
      try {
        await go(page, size);
        await shot(page, name, size);
      } catch (error) {
        console.log("FAILED", name, size, String(error).split("\n")[0]);
      }
      await page.keyboard.press("Escape").catch(() => {});
    }
    await context.close();
  }
} finally {
  if (THEME) await api("PUT", "/v1/themes/active", { id: "gary" });
  await browser.close();
}
