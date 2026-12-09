// Walks the browser-only demo (dist-demo served at DEMO_URL) and takes a picture of each screen,
// then plays the scripted turns. Fails on any page error or a /v1 request the demo can't answer.
// Usage: DEMO_URL=http://127.0.0.1:8791/demo/ node e2e/check-demo.mjs <outdir>
import { chromium, devices } from "@playwright/test";
import { mkdirSync } from "node:fs";

const out = process.argv[2] ?? "/tmp/demo-shots";
mkdirSync(out, { recursive: true });
const URL_ = process.env.DEMO_URL ?? "http://127.0.0.1:8791/demo/";
const problems = [];

const browser = await chromium.launch({
  args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"],
});

async function open(options) {
  const context = await browser.newContext({ colorScheme: "dark", ...options });
  const page = await context.newPage();
  page.on("crash", () => problems.push("CRASH"));
  page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error") problems.push(`console: ${m.text()}`);
  });
  await page.goto(URL_);
  await page.waitForFunction(() => document.querySelector(".rail, .tabbar")?.textContent, null, { timeout: 20000 });
  await page.waitForTimeout(2500);
  return page;
}

const page = await open({ viewport: { width: 1440, height: 920 } });
// the demo answers 404 for what it doesn't have: list them
await page.exposeFunction("noteMissing", (u) => problems.push(`missing: ${u}`));
await page.evaluate(() => {
  const f = window.fetch;
  window.fetch = async (...args) => {
    const r = await f(...args);
    if (r.status === 404) window.noteMissing(String(args[0]));
    return r;
  };
});

for (const [name, hash, wait] of [
  ["home", "#/", 2500],
  ["jobs", "#/jobs", 2000],
  ["skills", "#/skills", 1500],
  ["learning", "#/learning", 1500],
  ["memory", "#/memory", 7000],
  ["artifacts", "#/artifacts", 2500],
  ["vault", "#/vault", 1500],
  ["computer", "#/computer", 2000],
  ["settings", "#/settings", 1500],
  ["chat-old", "#/chat/20261201-141929-2a47", 2500],
  ["themes", "#/themes", 2000],
]) {
  await page.evaluate((h) => (window.location.hash = h), hash);
  await page.waitForTimeout(wait);
  await page.screenshot({ path: `${out}/${name}.png` });
  const text = (await page.locator("main, .main, body").first().innerText()).replace(/\s+/g, " ");
  const heap = await page.evaluate(() => Math.round((performance.memory?.usedJSHeapSize ?? 0) / 1e6));
  console.log("shot", name, heap, "MB |", text.slice(0, 600));
}

// a theme from the demo's marketplace, installed and worn, then Gary's own again
await page.locator('[data-testid="market-card"][data-id="gary-themes/paper"] [data-testid="theme-install"]').click();
await page.locator('[data-testid="theme-card"][data-id="gary-themes/paper"] [data-testid="theme-use"]').click();
await page.waitForTimeout(1200);
await page.screenshot({ path: `${out}/themes-paper.png` });
const worn = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--bg").trim());
if (worn !== "#f4efe6") problems.push(`the demo did not wear Paper (--bg ${worn})`);
await page.locator('[data-testid="theme-card"][data-id="gary"] [data-testid="theme-use"]').click();
await page.waitForTimeout(800);

// voice is off in the demo (no daemon to listen or speak): the mic button says so
await page.evaluate(() => (window.location.hash = "#/chat"));
await page.waitForTimeout(1200);
await page.locator('[data-testid="voice-open"]').click();
await page.waitForTimeout(400);
const why = (await page.locator('[data-testid="voice-why"]').textContent().catch(() => "")) ?? "";
if (!why.includes("Voice is off")) problems.push(`the demo's mic button did not say voice is off (${why})`);
await page.screenshot({ path: `${out}/voice-off.png` });

async function chat(text, file, approve) {
  await page.evaluate(() => (window.location.hash = "#/"));
  await page.waitForTimeout(800);
  await page.evaluate(() => (window.location.hash = "#/chat"));
  await page.waitForTimeout(1500);
  const n = page.getByRole("button", { name: /new chat/i }).first();
  if (await n.count()) await n.click().catch(() => {});
  await page.waitForTimeout(800);
  const box = page.locator("textarea").first();
  await box.fill(text);
  await box.press("Enter");
  if (approve !== undefined) {
    const button = page.getByRole("button", { name: approve ? /hold to approve/i : /^deny$/i }).first();
    await button.waitFor({ timeout: 15000 });
    await page.screenshot({ path: `${out}/${file}-approval.png` });
    if (approve) {
      const box = await button.boundingBox();
      await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
      await page.mouse.down();
      await page.waitForTimeout(2000);
      await page.mouse.up();
    } else await button.click();
  }
  await page.waitForTimeout(9000);
  await page.screenshot({ path: `${out}/${file}.png` });
  const shown = (await page.locator("body").innerText()).replace(/\s+/g, " ");
  const heap = await page.evaluate(() => Math.round((performance.memory?.usedJSHeapSize ?? 0) / 1e6));
  console.log("turn", file, heap, "MB |", shown.slice(-900));
}

await chat("Hi Gary, what can you do?", "turn-hello");
await chat("What did we decide about the Lisbon trip?", "turn-lisbon");
await chat("The nightly backup failed again. Find out why and fix it if it's simple.", "turn-backup");
await chat("Make me a page that shows my running this month", "turn-running");
await chat("The server is almost out of disk. Clean it up.", "turn-disk", true);
await chat("Can you clean up the disk?", "turn-disk-denied", false);

const phone = await open({ ...devices["iPhone 15 Pro"] });
await phone.screenshot({ path: `${out}/phone-home.png`, timeout: 60000 }).catch(() => {});
console.log("phone |", (await phone.locator("body").innerText()).replace(/\s+/g, " ").slice(0, 300));

await browser.close();
console.log(problems.length ? `PROBLEMS:\n${[...new Set(problems)].join("\n")}` : "no problems");
