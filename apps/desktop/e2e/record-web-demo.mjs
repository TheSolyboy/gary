// Records what the demo daemon answers, for the browser-only demo (apps/desktop --mode demo).
// Walks every screen of the web UI against the demo daemon (scripts/readme_demo) and keeps every
// GET /v1 answer, then asks the API directly for what the walk did not open.
//
// Usage (from apps/desktop): GARY_E2E_HOME=/tmp/gary-demo/home/.gary node e2e/record-web-demo.mjs out.json
import { chromium } from "@playwright/test";
import { readFileSync, writeFileSync } from "node:fs";

const out = process.argv[2] ?? "demo-fixtures.json";
const url = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7527";
const home = process.env.GARY_E2E_HOME;
if (!home) throw new Error("set GARY_E2E_HOME");
const token = readFileSync(`${home}/serve.token`, "utf8").trim();
const STREAM = /\/(turns|watch|events|frames)(\?|$)/;

const fixtures = {};
const keep = async (method, path, response) => {
  const type = response.headers()["content-type"] ?? response.headers().get?.("content-type") ?? "";
  const status = response.status();
  const buf = Buffer.from(await response.body());
  const entry = { status, type };
  if (/json|text|svg|html/.test(type)) entry.text = buf.toString("utf8");
  else entry.b64 = buf.toString("base64");
  fixtures[`${method} ${path}`] = entry;
};

const api = async (path) => {
  const response = await fetch(`${url}${path}`, { headers: { Authorization: `Bearer ${token}` } });
  const buf = Buffer.from(await response.arrayBuffer());
  const type = response.headers.get("content-type") ?? "";
  const entry = { status: response.status, type };
  if (/json|text|svg|html/.test(type)) entry.text = buf.toString("utf8");
  else entry.b64 = buf.toString("base64");
  fixtures[`GET ${path}`] ??= entry;
  return entry.text && type.includes("json") ? JSON.parse(entry.text) : null;
};

const browser = await chromium.launch({
  args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"],
});
const context = await browser.newContext({ viewport: { width: 1440, height: 960 }, colorScheme: "dark" });
const page = await context.newPage();
page.on("response", async (response) => {
  const request = response.request();
  const u = new URL(request.url());
  if (!u.pathname.startsWith("/v1/") || STREAM.test(u.pathname)) return;
  if (request.method() !== "GET") return;
  try {
    await keep("GET", u.pathname + u.search, response);
  } catch {
    /* gone with a navigation */
  }
});

await page.goto(url + "/");
await page.waitForSelector("#token");
await page.fill("#token", token);
await page.click('button[type="submit"]');
await page.waitForTimeout(4000);

const visit = async (hash, wait = 2500) => {
  await page.evaluate((h) => (window.location.hash = h), hash);
  await page.waitForTimeout(wait);
  console.log("visited", hash);
};

const sessions = (await api("/v1/sessions?limit=200")).sessions;
const jobs = (await api("/v1/jobs")).jobs ?? [];
const skills = (await api("/v1/skills")).skills ?? [];
const artifacts = (await api("/v1/artifacts")).artifacts ?? [];

for (const hash of ["#/", "#/jobs", "#/skills", "#/learning", "#/memory", "#/artifacts", "#/vault", "#/computer", "#/settings"]) {
  await visit(hash, hash === "#/memory" ? 8000 : 3000);
}
for (const section of ["model", "memory", "agents", "channels", "mcp", "connections", "vault", "computer", "trust", "usage", "about", "web", "learning", "appearance", "apps"]) {
  await visit(`#/settings/${section}`, 1200);
}
for (const s of sessions) {
  await visit(`#/chat/${encodeURIComponent(s.id)}`, 2500);
  await visit(`#/memory/${encodeURIComponent(s.id)}`, 1500);
}
for (const a of artifacts) await visit(`#/artifacts/${encodeURIComponent(a.id)}`, 1500);
// open each job and skill row: the screens load details on click
await visit("#/jobs", 2000);
for (const row of await page.locator('[data-testid^="job-row"], [data-testid="job"]').all()) {
  await row.click().catch(() => {});
  await page.waitForTimeout(800);
}
await visit("#/skills", 2000);
for (const row of await page.locator('[data-testid^="skill-row"], [data-testid="skill"]').all()) {
  await row.click().catch(() => {});
  await page.waitForTimeout(800);
}

// what the walk may have missed
for (const s of sessions) {
  await api(`/v1/sessions/${encodeURIComponent(s.id)}?messages=1`);
  await api(`/v1/sessions/${encodeURIComponent(s.id)}`);
  await api(`/v1/sessions/${encodeURIComponent(s.id)}/memory`);
  await api(`/v1/sessions/${encodeURIComponent(s.id)}/processes`);
  await api(`/v1/computer/log?session=${encodeURIComponent(s.id)}`);
}
for (const j of jobs) {
  await api(`/v1/jobs/${encodeURIComponent(j.id)}`);
  await api(`/v1/jobs/${encodeURIComponent(j.id)}/runs`);
}
for (const s of skills) await api(`/v1/skills/${encodeURIComponent(s.name ?? s.id)}`);
for (const a of artifacts) {
  const detail = await api(`/v1/artifacts/${encodeURIComponent(a.id)}`);
  for (const h of detail?.history ?? []) await api(`/v1/artifacts/${encodeURIComponent(a.id)}?version=${h.version}`);
}
const log = await api("/v1/computer/log");
for (const step of log?.steps ?? []) {
  for (const which of ["before", "after"]) await api(`/v1/computer/log/${step.step ?? step.id}/${which}.jpg`);
}
for (const p of ["/v1/health", "/v1/status", "/v1/models", "/v1/agents", "/v1/config", "/v1/channels", "/v1/vault", "/v1/vault/items", "/v1/vault/uses", "/v1/trust", "/v1/trust/log", "/v1/usage?days=28", "/v1/learning?agent=gary", "/v1/learning/log", "/v1/memory/banks", "/v1/memory/stats", "/v1/memory/gate", "/v1/memory/documents?limit=10", "/v1/memory/entities?limit=50", "/v1/memory/memories?limit=50", "/v1/memory/graph?limit=all", "/v1/web/session"]) {
  await api(p);
}

await browser.close();
writeFileSync(out, JSON.stringify({ recorded_at: Date.now() / 1000, fixtures }));
console.log("kept", Object.keys(fixtures).length, "answers");
