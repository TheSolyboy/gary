// The README's screenshots (docs/readme/), against a demo daemon whose sessions, memories, jobs
// and usage are all made up: a scripted model, a fake memory engine, no real bank.
//
//   live    new chats in the app: the backup fix, the memory recall, an artifact, and one turn
//           left waiting at an approval that is never given (Home shows it as running)
//   staged  after the demo database is moved to one evening (stage.py): Home, Memory, Jobs,
//           the phone, and the other pages. The browser's clock is set to the same evening.
//
// Usage: node e2e/shoot-readme.mjs <outdir> live|staged [only ...]
//   GARY_E2E_URL / GARY_E2E_HOME   the demo daemon
import { chromium, devices } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";

const out = process.argv[2] ?? "../../docs/readme";
const phase = process.argv[3] ?? "live";
const only = new Set(process.argv.slice(4));
const want = (part) => only.size === 0 || only.has(part);
mkdirSync(out, { recursive: true });
const url = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7527";
const home = process.env.GARY_E2E_HOME;
if (!home) throw new Error("set GARY_E2E_HOME");
const token = readFileSync(`${home}/serve.token`, "utf8").trim();
const APP = "http://127.0.0.1:1420/";
const EVENING = new Date("2026-11-30T21:40:30+01:00");
const api = async (path) =>
  (await fetch(`${url}${path}`, { headers: { Authorization: `Bearer ${token}` } })).json();

const browser = await chromium.launch({
  args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"],
});
const WIDE = { viewport: { width: 1440, height: 980 }, deviceScaleFactor: 2 };
const PHONE = { ...devices["iPhone 15 Pro"] };

// The browser's clock says 30 November, the daemon's says December: Home's month card gets
// November from the same daily totals the daemon sent.
function november(usage) {
  const days = usage.daily.filter((d) => d.day.startsWith("2026-11"));
  const month = { input_tokens: 0, output_tokens: 0, cache_read_tokens: 0, cache_write_tokens: 0, requests: 0, total_tokens: 0 };
  for (const d of days) for (const k of Object.keys(month)) month[k] += d[k];
  const start = new Date("2026-11-01T00:00:00+01:00").getTime() / 1000;
  return { ...usage, month, month_daily: days, month_start: start, month_by_model: usage.by_model };
}

async function open(options = WIDE, clock = false) {
  const context = await browser.newContext({ colorScheme: "dark", timezoneId: "Europe/Oslo", ...options });
  const page = await context.newPage();
  page.on("pageerror", (e) => console.log("pageerror:", e.message));
  if (clock) await page.clock.setSystemTime(EVENING); // the 3D view stalls under a set clock
  // stills: the memory flow's sparks would sit on top of the text
  if (phase === "live") await page.addInitScript(() => localStorage.setItem("gary.motion", "reduced"));
  // the demo home lives in /tmp; the pictures say it is Alex's
  await page.route(`${url}/**`, async (route) => {
    const request = route.request();
    if (request.method() !== "GET" || /events|stream|watch|attach|live|turns|frames|\.jpg/.test(request.url())) return route.continue();
    let response;
    try {
      response = await route.fetch();
    } catch {
      return route.continue().catch(() => {});
    }
    const type = response.headers()["content-type"] ?? "";
    if (!type.includes("json")) return route.fulfill({ response });
    let body = (await response.text()).replaceAll("/tmp/gary-demo/home", "/home/alex");
    if (clock && /\/v1\/usage/.test(request.url())) body = JSON.stringify(november(JSON.parse(body)));
    return route.fulfill({ response, body });
  });
  await page.goto(APP);
  await page.waitForSelector('[data-testid="connect"]');
  await page.fill("#url", url);
  await page.fill("#token", token);
  await page.click('button[type="submit"]');
  await page.waitForSelector('[data-testid="sessions-table"]', { timeout: 15000 });
  return { page, context };
}

const shot = async (page, name, wait = 900, options = {}) => {
  await page.waitForTimeout(wait);
  await page.screenshot({ path: `${out}/${name}.png`, ...options });
  console.log("shot", name);
};

async function send(page, text) {
  await page.goto(`${APP}#/chat`);
  await page.getByTestId("new-chat").first().click();
  await page.getByLabel("Message").fill(text);
  await page.getByTestId("send").click();
  await page.getByTestId("stop").waitFor({ timeout: 15000 });
}
const finished = (page) => page.getByTestId("stop").waitFor({ state: "detached", timeout: 60000 });

if (phase === "live") {
  if (want("chat")) {
    const { page, context } = await open();
    await send(page, "The nightly backup failed again. Find out why and fix it if it's simple.");
    await page.getByTestId("tool-group").first().waitFor({ timeout: 30000 });
    await shot(page, "chat-working", 1500);
    await finished(page);
    await page.getByTestId("tool-group-summary").first().click();
    await shot(page, "chat", 2500);
    await context.close();
  }
  if (want("recall")) {
    const { page, context } = await open();
    await send(page, "What did we decide about the Lisbon trip?");
    await finished(page);
    await shot(page, "recall", 6000);
    await context.close();
  }
  if (want("artifact")) {
    const { page, context } = await open();
    await send(page, "Make me a page that shows my running this month");
    await finished(page);
    await page.getByTestId("artifact-panel").waitFor({ timeout: 10000 }).catch(() => {});
    await shot(page, "artifact", 2500);
    await context.close();
  }
  if (want("computer")) {
    const { page, context } = await open();
    await send(page, "What's worth seeing in Sintra? Have a look online.");
    await page.getByTestId("computer-panel").waitFor({ timeout: 60000 });
    await page.waitForTimeout(9000); // the page loads in the box
    await shot(page, "computer-chat", 0);
    await finished(page);
    await page.goto(`${APP}#/computer`);
    await page.getByTestId("computer-view").waitFor({ timeout: 20000 });
    await shot(page, "computer", 4000);
    await context.close();
  }
  if (want("approval")) {
    const { page, context } = await open();
    await send(page, "The server is almost out of disk. Clean it up.");
    await page.getByTestId("approve").waitFor({ timeout: 30000 });
    await shot(page, "approval", 6000);
    await context.close(); // the turn waits on in the daemon
  }
}

if (phase === "staged") {
  const sessions = (await api("/v1/sessions?limit=50")).sessions;
  const byTitle = (start) => sessions.find((s) => s.title.startsWith(start))?.id;
  if (want("home")) {
    const { page, context } = await open(WIDE, true);
    await page.waitForTimeout(5000);
    // down to where the Memory band starts: the band is taller than the window
    const band = await page.getByTestId("home-memory").boundingBox();
    const height = Math.min(980, Math.round(band ? band.y - 4 : 980));
    await shot(page, "home", 0, { clip: { x: 0, y: 0, width: 1440, height } });
    await context.close();
  }
  if (want("memory")) {
    const { page, context } = await open();
    await page.goto(`${APP}#/memory`);
    await page.waitForSelector('[data-testid="constellation"]', { timeout: 30000 });
    await page.waitForTimeout(8000);
    await page.getByLabel("Zoom in").click();
    await shot(page, "memory", 6000);
    await context.close();
  }
  if (want("vault")) {
    const { page, context } = await open(WIDE, true);
    await page.goto(`${APP}#/vault`);
    await page.getByTestId("vault-row").first().waitFor({ timeout: 20000 });
    await shot(page, "vault-list", 1500);
    await page.getByTestId("vault-row").filter({ hasText: "github.com" }).first().click();
    await page.getByTestId("vault-item").waitFor();
    await shot(page, "vault", 1500);
    await context.close();
  }
  if (want("jobs")) {
    const { page, context } = await open(WIDE, true);
    await page.goto(`${APP}#/jobs`);
    await shot(page, "jobs", 2000);
    await context.close();
  }
  if (want("phone")) {
    let { page, context } = await open(PHONE, true);
    await shot(page, "phone-home", 4000);
    await context.close();
    ({ page, context } = await open(PHONE));
    await page.goto(`${APP}#/chat/${byTitle("The nightly backup")}`);
    await shot(page, "phone-chat", 2500);
    await page.goto(`${APP}#/memory`);
    await shot(page, "phone-memory", 7000);
    await context.close();
  }
  if (want("pages")) {
    const { page, context } = await open();
    for (const name of ["skills", "settings", "artifacts", "learning"]) {
      await page.goto(`${APP}#/${name}`);
      await shot(page, name, 2000);
    }
    await context.close();
  }
}

await browser.close();
