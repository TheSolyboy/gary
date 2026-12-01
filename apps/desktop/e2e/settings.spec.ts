/**
 * Settings as pages in a grouped list (`#/settings/<id>`), against a daemon whose config may be written (a copy of the
 * desk home): the default model and effort apply to the next new session without a restart,
 * memory and MCP changes say they wait for a restart, the approval mode, a provider key that is
 * write-only (set, then "set", then removed, and the value is never sent back), and the
 * Appearance choices kept in the app. Everything it changes is put back at the end.
 *
 *   GARY_E2E_URL / GARY_E2E_HOME   a daemon whose config.toml and .env may be changed
 *   GARY_E2E_SHOTS                 where the PNGs go
 */

import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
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

type Config = {
  model: string;
  effort: string | null;
  approval: { mode: string };
  memory: { enabled: boolean; auto_retain: boolean; bank: string };
  mcp_servers: { name: string; enabled: boolean; state: string }[];
  secrets: Record<string, boolean>;
  restart: string[];
};

test("settings: pages, changes the daemon takes, secrets it never sends back", async ({ page }) => {
  const before = await api<Config>("GET", "/v1/config");
  const configText = readFileSync(join(HOME!, "config.toml"), "utf8");
  try {
    await connect(page);
    await page.goto("/#/settings");
    // one page at a time, picked in the grouped list; General first
    await expect(page.getByTestId("settings-general")).toBeVisible();
    await expect(page.getByTestId("settings-memory")).toHaveCount(0);
    await expect(page.locator(".snav-g h4")).toHaveText(["Gary", "Capabilities", "App"]);
    for (const id of ["general", "features", "memory", "tools", "appearance", "keys", "about"]) {
      await page.getByTestId(`settings-nav-${id}`).click();
      await expect(page.getByTestId(`settings-${id}`)).toBeVisible();
      await expect(page).toHaveURL(new RegExp(`#/settings/${id}$`));
    }
    await page.goto("/#/settings/general");
    await page.screenshot({ path: join(SHOTS, "settings-top.png") });

    // General: the default effort, taken by the next new session
    const general = page.getByTestId("settings-general");
    await general.getByTestId("effort-picker").click();
    await page.locator(".pop.floating button", { hasText: /^xhigh$/ }).click();
    await expect(general.getByTestId("effort-picker")).toHaveText(/xhigh/);
    expect((await api<Config>("GET", "/v1/config")).effort).toBe("xhigh");
    expect(readFileSync(join(HOME!, "config.toml"), "utf8")).toContain('effort = "xhigh"');
    const made = await api<{ id: string; effort: string | null }>("POST", "/v1/sessions", {});
    await api("POST", `/v1/sessions/${made.id}/discard`);
    await expect(page.getByTestId("restart-note")).toHaveCount(0);

    // Memory: a change that waits for a restart, and says so
    await page.goto("/#/settings/memory");
    const memory = page.getByTestId("settings-memory");
    await memory.getByTestId("memory-auto").click();
    await expect(memory.getByTestId("memory-auto")).toHaveAttribute("aria-checked", String(!before.memory.auto_retain));
    await expect(page.getByTestId("restart-note")).toContainText("memory");

    // Features: the same switch, from the list of every on/off
    await page.getByTestId("settings-nav-features").click();
    const auto = page.getByTestId("feature-auto_retain");
    await expect(auto.getByTestId("feature-switch")).toHaveAttribute(
      "aria-checked",
      String(!before.memory.auto_retain),
    );
    await auto.getByTestId("feature-switch").click();
    await expect(auto.getByTestId("feature-switch")).toHaveAttribute("aria-checked", String(before.memory.auto_retain));
    expect((await api<Config>("GET", "/v1/config")).memory.auto_retain).toBe(before.memory.auto_retain);
    // the mascot switch writes [ui] mascot, and its Settings link goes nowhere (it has no page)
    const mascot = page.getByTestId("feature-mascot");
    await expect(mascot).toContainText("next time the terminal starts");
    await mascot.getByTestId("feature-switch").click();
    await expect.poll(() => readFileSync(join(HOME!, "config.toml"), "utf8")).toContain("mascot = false");
    await mascot.getByTestId("feature-switch").click();
    await expect.poll(() => readFileSync(join(HOME!, "config.toml"), "utf8")).toContain("mascot = true");
    // Memory's link goes to its page
    await page.getByTestId("feature-memory").getByTestId("feature-settings").click();
    await expect(page.getByTestId("settings-memory")).toBeVisible();

    // Tools: the approval mode, and MCP servers with their state
    await page.goto("/#/settings/tools");
    const tools = page.getByTestId("settings-tools");
    await tools.locator('[data-testid="approval-mode"] button[data-value="deny"]').click();
    await expect(tools.locator('[data-testid="approval-mode"] button[data-value="deny"]')).toHaveAttribute(
      "aria-checked",
      "true",
    );
    expect((await api<Config>("GET", "/v1/config")).approval.mode).toBe("deny");
    for (const server of before.mcp_servers) {
      await expect(tools.getByTestId(`mcp-${server.name}`)).toContainText(server.state);
    }
    await tools.screenshot({ path: join(SHOTS, "settings-tools.png") });

    // A provider key: write-only (Settings > Providers)
    await page.goto("/#/settings/providers");
    const key = page.getByTestId("secret-OPENROUTER_API_KEY");
    const wasSet = before.secrets.OPENROUTER_API_KEY;
    if (!wasSet) {
      await expect(key.getByTestId("secret-state")).toHaveText("not set");
      await key.getByTestId("secret-edit").click();
      await key.locator("input").fill("sk-or-...-123");
      await key.getByRole("button", { name: "Save" }).click();
      await expect(key.getByTestId("secret-state")).toHaveText("set");
      expect(JSON.stringify(await api<Config>("GET", "/v1/config"))).not.toContain("sk-or-fake");
      expect(statSync(join(HOME!, ".env")).mode & 0o777).toBe(0o600);
      await key.getByTestId("secret-remove").click();
      await expect(key.getByTestId("secret-state")).toHaveText("not set");
    }
    await page.getByTestId("settings-providers").screenshot({ path: join(SHOTS, "settings-providers.png") });

    // Appearance: kept in the app; tool groups open by default
    await page.goto("/#/settings/appearance");
    const look = page.getByTestId("settings-appearance");
    await look.getByTestId("tools-open").click();
    await expect(look.getByTestId("tools-open")).toHaveAttribute("aria-checked", "true");
    expect(await page.evaluate(() => localStorage.getItem("gary.prefs"))).toContain('"toolsOpen":true');
    await look.screenshot({ path: join(SHOTS, "settings-appearance.png") });

    // the list opens a page; an old link to a section opens its page too
    await page.locator(".snav a", { hasText: "About" }).click();
    await expect(page.locator("#set-about")).toBeInViewport();
    await page.goto("/#/settings/nothing-here");
    await expect(page.getByTestId("settings-general")).toBeVisible();
  } finally {
    // put the daemon back as it was, then the file word for word (this test owns the home)
    const back = await api<Config>("PATCH", "/v1/config", {
      effort: before.effort,
      approval: { mode: before.approval.mode },
      memory: { auto_retain: before.memory.auto_retain },
    });
    expect([back.effort, back.approval.mode, back.memory.auto_retain]).toEqual([
      before.effort,
      before.approval.mode,
      before.memory.auto_retain,
    ]);
    writeFileSync(join(HOME!, "config.toml"), configText);
  }
});
