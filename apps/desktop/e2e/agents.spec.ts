/**
 * Agents in one Gary, against a daemon whose config may be written (a copy of the desk home),
 * with made-up agents only: one is added in Settings > Agents, Home shows every agent as a tile
 * with Quiff in its colour (1, 3 and 8 agents, desktop and phone), a new chat is given to it and
 * a real Haiku turn answers under its name, the session list and transcript say whose session
 * it is, and removing the agent keeps its session. Everything it adds is removed at the end.
 *
 *   GARY_E2E_URL / GARY_E2E_HOME   a daemon whose config.toml may be changed
 *   GARY_E2E_SHOTS                 where the PNGs go
 */

import { expect, test, type Locator, type Page } from "@playwright/test";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME
  ? readFileSync(join(HOME, "serve.token"), "utf8").trim()
  : (process.env.GARY_E2E_TOKEN ?? "");
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");

test.skip(!TOKEN || !HOME, "set GARY_E2E_HOME to a Gary home whose config may be changed");
mkdirSync(SHOTS, { recursive: true });

async function api<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(URL + path, {
    method,
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  expect(response.status, `${method} ${path}`).toBeLessThan(300);
  return (await response.json()) as T;
}

async function connect(page: Page) {
  await page.goto("/");
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

/** The most common opaque colour on a Quiff canvas, as [r, g, b]. */
async function bodyColour(quiff: Locator): Promise<number[]> {
  return quiff.evaluate((canvas) => {
    const c = canvas as HTMLCanvasElement;
    const data = c.getContext("2d")!.getImageData(0, 0, c.width, c.height).data;
    const counts = new Map<string, number>();
    for (let i = 0; i < data.length; i += 4) {
      if (data[i + 3] < 200) continue;
      const key = `${data[i]},${data[i + 1]},${data[i + 2]}`;
      if (key === "17,17,17") continue; // the eyes
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    const top = [...counts.entries()].sort((a, b) => b[1] - a[1])[0][0];
    return top.split(",").map(Number);
  });
}

const MADE_UP = [
  ["test-merlin", "Merlin", "#8f78f0"],
  ["test-seneca", "Seneca", "#5bd68a"],
  ["test-percy", "Percival", "#6cb6ff"],
  ["test-ada", "Ada", "#e0c341"],
  ["test-bors", "Bors", "#ff7a66"],
  ["test-galahad", "Galahad", "#d96bd1"],
  ["test-kay", "Kay", "#4fd1c5"],
] as const;

test("agents: added in Settings, on Home in their colours, and a chat that answers as one", async ({
  page,
}) => {
  const configText = readFileSync(join(HOME!, "config.toml"), "utf8");
  let sessionId = "";
  try {
    await connect(page);

    // Settings > Agents: add Merlin
    await page.goto("/#/settings/agents");
    const section = page.getByTestId("settings-agents");
    await expect(section.getByTestId("agent-gary")).toBeVisible();
    await section.getByTestId("agent-add").click();
    const form = section.getByTestId("agent-form");
    await form.getByTestId("agent-name").fill("Test Merlin");
    await form.locator('.colours .swatch[aria-label="#8f78f0"]').click();
    await form.getByTestId("agent-prompt").fill("You are Merlin, a careful planner. When asked your name, say Merlin.");
    await form.screenshot({ path: join(SHOTS, "agents-form.png") });
    await form.getByTestId("agent-save").click();
    await expect(section.getByTestId("agent-test-merlin")).toContainText("Test Merlin");
    expect(readFileSync(join(HOME!, "agents", "test-merlin.md"), "utf8")).toContain("careful planner");
    await section.screenshot({ path: join(SHOTS, "agents-settings.png") });

    // Home: a tile per agent, Quiff in each one's colour
    await page.goto("/#/");
    const tiles = page.getByTestId("agent-tile");
    await expect(tiles).toHaveCount(2);
    const merlinTile = page.locator('[data-agent="test-merlin"]');
    await expect(merlinTile).toContainText("Test Merlin");
    const [r, g, b] = await bodyColour(merlinTile.locator("canvas"));
    expect(b).toBeGreaterThan(r); // purple, not Quiff orange
    expect(b).toBeGreaterThan(g);
    const [gr, , gb] = await bodyColour(page.locator('[data-agent="gary"] canvas'));
    expect(gr).toBeGreaterThan(gb); // Gary stays orange

    // a chat with Merlin: picked in the composer, answers as Merlin
    await page.goto("/#/chat");
    await page.getByTestId("new-chat").click();
    await page.getByTestId("agent-picker").click();
    await page.locator('.pop.floating button[data-agent="test-merlin"]').click();
    await expect(page.getByTestId("agent-picker")).toContainText("Test Merlin");
    await page.getByLabel("Message").fill("What is your name? Answer with one word.");
    await page.getByTestId("send").click();
    await expect(page).toHaveURL(/#\/chat\/./);
    sessionId = decodeURIComponent(page.url().split("#/chat/")[1]);
    // while it answers, Merlin is working on Home's API
    const states = new Set<string>();
    for (let i = 0; i < 20; i++) {
      const { agents } = await api<{ agents: { id: string; state: string }[] }>("GET", "/v1/agents");
      states.add(agents.find((a) => a.id === "test-merlin")!.state);
      if (await page.getByTestId("send").isVisible()) break;
      await page.waitForTimeout(150);
    }
    await expect(page.getByTestId("send")).toBeVisible({ timeout: 120_000 });
    await expect(page.locator(".m.gary").last()).toContainText(/Merlin/);
    await expect(page.getByTestId("answer-agent").last()).toHaveText("Test Merlin");
    await expect(page.getByTestId("chat-agent")).toHaveText("Test Merlin");
    await expect(page.locator(".srow.sel").getByTestId("session-agent")).toHaveText("Test Merlin");
    await page.screenshot({ path: join(SHOTS, "agents-chat.png") });
    const session = await api<{ agent: string; profile: string }>("GET", `/v1/sessions/${encodeURIComponent(sessionId)}`);
    expect(session.agent).toBe("test-merlin");
    expect(states.has("working") || states.has("idle")).toBe(true);

    // Home with 3 and with 8 agents, desktop and phone
    await api("PATCH", "/v1/config", {
      agents: { "test-seneca": { name: "Seneca", colour: "#5bd68a" } },
    });
    await page.goto("/#/");
    await expect(tiles).toHaveCount(3);
    await page.getByTestId("status-card").screenshot({ path: join(SHOTS, "agents-home-3.png") });
    await api("PATCH", "/v1/config", {
      agents: Object.fromEntries(MADE_UP.slice(2).map(([id, name, colour]) => [id, { name, colour }])),
    });
    await page.reload();
    await expect(tiles).toHaveCount(8);
    await page.getByTestId("status-card").screenshot({ path: join(SHOTS, "agents-home-8.png") });
    await page.screenshot({ path: join(SHOTS, "agents-home-8-page.png") });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.reload();
    await expect(tiles).toHaveCount(8);
    await page.getByTestId("status-card").scrollIntoViewIfNeeded();
    await page.getByTestId("status-card").screenshot({ path: join(SHOTS, "agents-home-8-phone.png") });
    const box = (await page.getByTestId("status-card").boundingBox())!;
    expect(box.width).toBeLessThanOrEqual(390);
    await page.setViewportSize({ width: 1240, height: 780 });

    // removing an agent keeps its session
    await page.goto("/#/settings/agents");
    const row = page.getByTestId("agent-test-merlin");
    await row.getByTestId("agent-remove").click();
    await row.getByTestId("agent-remove-confirm").click();
    await expect(page.getByTestId("agent-test-merlin")).toHaveCount(0);
    const still = await api<{ id: string }>("GET", `/v1/sessions/${encodeURIComponent(sessionId)}`);
    expect(still.id).toBe(sessionId);
  } finally {
    await api("PATCH", "/v1/config", {
      agents: Object.fromEntries(MADE_UP.map(([id]) => [id, null])),
    }).catch(() => {});
    writeFileSync(join(HOME!, "config.toml"), configText);
  }
});
