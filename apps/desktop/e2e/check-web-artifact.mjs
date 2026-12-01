// The web UI (served by gary serve, with its own CSP) shows an html artifact and its script runs.
//   GARY_E2E_HOME=<home> node e2e/check-web-artifact.mjs <outdir>
import { chromium } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const URL = "http://127.0.0.1:7517";
const TOKEN = readFileSync(join(process.env.GARY_E2E_HOME, "serve.token"), "utf8").trim();
const OUT = process.argv[2] ?? "shots";
const H = { Authorization: `Bearer ${TOKEN}` };
const list = (await (await fetch(`${URL}/v1/artifacts?kind=html`, { headers: H })).json()).artifacts;
const timer = list.find((a) => a.title === "Focus timer") ?? list[0];

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1240, height: 780 }, deviceScaleFactor: 2, colorScheme: "dark" });
const blocked = [];
page.on("console", (m) => /Content Security Policy|Refused/.test(m.text()) && blocked.push(m.text().slice(0, 160)));
await page.goto(URL + "/");
await page.locator("input").first().fill(TOKEN);
await page.keyboard.press("Enter");
await page.waitForTimeout(1500);
await page.goto(`${URL}/#/artifacts/${timer.id}`);
const frame = page.frameLocator('[data-testid="artifact-frame"]');
await frame.locator("#t").waitFor({ timeout: 15_000 });
const before = await frame.locator("#t").innerText();
await frame.locator("#go").click();
await page.waitForTimeout(2200);
const after = await frame.locator("#t").innerText();
console.log("web UI:", JSON.stringify({ before, after, runs: before !== after }));
console.log("CSP complaints:", blocked.length ? blocked : "none");
await page.screenshot({ path: join(OUT, "13-web-ui-viewer.png") });
await browser.close();
