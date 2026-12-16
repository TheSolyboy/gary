/**
 * Auto in the web UI against a real daemon and a fake model (no real calls): Auto first in every
 * picker (a chat, a new chat, Home, the default, an agent), Settings > Auto, the composer's switch
 * and /smart and /fast, the hand-over line, "Ask the smart model instead", which model answered,
 * the usage split, and a daemon without Auto (answered below API 34) showing no trace of it.
 * Desktop and a 390 px phone, in a dark and a light theme (GARY_E2E_THEME=file/paper).
 *
 *   python -m tests.fake_auto_model --port 7701
 *   GARY_HOME=<throwaway> gary serve --port 7702     # tests/fake_auto_model.py says the config:
 *       # model = "lokal/auto-smart", [providers.lokal] type = "openai", base_url =
 *       # "http://127.0.0.1:7701/v1", [auto] fast = "lokal/auto-fast", [memory] enabled = false,
 *       # [security] sandbox = false, [approval] mode = "allow", agents "merlin" (auto = true) and
 *       # "seneca"
 *   GARY_E2E_URL / GARY_E2E_HOME / GARY_E2E_FAKE   that daemon, its home, the fake model
 *   GARY_E2E_THEME   a theme id to wear (file/paper is made here: a light one)
 *   GARY_E2E_SHOTS   where the PNGs go
 */

import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const URL = (process.env.GARY_E2E_URL ?? "http://127.0.0.1:7702").replace(/\/$/, "");
const FAKE = (process.env.GARY_E2E_FAKE ?? "http://127.0.0.1:7701").replace(/\/$/, "");
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME && existsSync(join(HOME, "serve.token")) ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const THEME = process.env.GARY_E2E_THEME ?? "gary";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots", "auto");
const scheme = THEME === "gary" ? "dark" : "light";

test.skip(!TOKEN, "set GARY_E2E_HOME to a throwaway Gary home and run the fake model");
test.describe.configure({ mode: "serial" });
mkdirSync(SHOTS, { recursive: true });

const phone = (info: TestInfo) => info.project.name === "phone";

// --- the daemon and the fake model ------------------------------------------------------------

async function api<T = any>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(URL + path, {
    ...init,
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
  });
  const text = await response.text();
  if (!response.ok) throw new Error(`${path}: ${response.status} ${text}`);
  return (text ? JSON.parse(text) : null) as T;
}

const patch = (body: unknown) => api("/v1/config", { method: "PATCH", body: JSON.stringify(body) });

async function asked(): Promise<{ model: string; text: string; hand_over: boolean }[]> {
  return (await (await fetch(`${FAKE}/_fake`)).json()).asked;
}
async function forget(hold = 0) {
  await fetch(`${FAKE}/_fake`, { method: "POST", body: JSON.stringify({ reset: true, hold }) });
}

const FAST = "auto-fast";
const SMART = "auto-smart";

test.beforeAll(async () => {
  const dir = join(HOME!, "themes", "paper");
  mkdirSync(dir, { recursive: true });
  writeFileSync(
    join(dir, "gary-theme.json"),
    JSON.stringify({
      gary_theme: 2,
      name: "Paper",
      author: "tests",
      colors: { bg: "#f6f1ea", accent: "#c4601a", text: "#2a211b" },
    }),
  );
  await api("/v1/themes/active", { method: "PUT", body: JSON.stringify({ id: THEME }) });
  // the fake's fast model is named in the config: no automatic one is found for its provider
  await patch({ auto: { default: false, fast_effort: null, smart_effort: null, smart: null, fast: `lokal/${FAST}` } });
  await patch({ agents: { seneca: { auto: null } } });
});

test.afterAll(async () => {
  await api("/v1/themes/active", { method: "PUT", body: JSON.stringify({ id: "gary" }) });
  await patch({ auto: { default: false } });
  await patch({ agents: { seneca: { auto: null } } });
});

// --- the page ---------------------------------------------------------------------------------

async function signIn(page: Page) {
  await page.addInitScript(() => localStorage.setItem("gary.motion", "reduced"));
  await page.goto(URL + "/");
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

async function open(page: Page, hash: string) {
  await page.evaluate((to) => {
    window.location.hash = to;
  }, hash);
}

async function shot(page: Page, info: TestInfo, name: string) {
  await page.waitForTimeout(450);
  await page.screenshot({ path: join(SHOTS, `${info.project.name}-${scheme}-${name}.png`) });
}

/** A new chat's composer, then the message. Returns once the chat page is open. */
async function say(page: Page, text: string) {
  const box = page.getByLabel("Message", { exact: true });
  await box.fill(text);
  await page.getByTestId("send").click();
}

async function turnDone(page: Page) {
  await expect(page.getByTestId("stop")).toHaveCount(0, { timeout: 60_000 });
}

const answers = (page: Page) => page.locator(".m.gary");
const lastAnswer = (page: Page) => answers(page).last();

const sessionId = (page: Page) => decodeURIComponent(page.url().split("/chat/")[1] ?? "");

// A session that every test below goes on in.
let chat = "";

test.describe.serial("Auto", () => {
  test("Settings > General: Auto first in the default model picker; Settings > Auto", async ({ page }, info) => {
    await signIn(page);
    await open(page, "#/settings/general");
    await page.getByTestId("default-model-picker").click();
    const auto = page.getByTestId("default-model-picker-auto");
    await expect(auto).toBeVisible();
    await expect(auto).toContainText("auto-fast answers, hands hard messages to auto-smart");
    // Auto is the first choice of the menu
    await expect(page.locator(".pop.floating button").first()).toHaveAttribute("data-testid", "default-model-picker-auto");
    await shot(page, info, "settings-default-model-picker");
    await auto.click();
    await expect.poll(async () => (await api("/v1/config")).auto.default).toBe(true);
    await expect(page.getByTestId("default-model-picker")).toContainText("Auto");
    await shot(page, info, "settings-general-auto-default");

    // Settings > Auto, listed in the nav
    await open(page, "#/settings/auto");
    await expect(page.getByTestId("settings-auto")).toBeVisible();
    const measured = page.getByTestId("auto-measured");
    await expect(measured).toContainText("handed over 2 of 3 hard messages and none of the easy ones");
    await expect(measured).toContainText("Use /smart, or the switch, when one matters.");
    await expect(page.getByTestId("auto-measured-on")).toContainText("Other models are not measured.");
    await expect(page.getByTestId("auto-default")).toHaveAttribute("aria-checked", "true");
    await shot(page, info, "settings-auto");

    // the efforts and the models, each written to the daemon's config
    await page.getByTestId("auto-fast-effort").click();
    await page.locator(".pop.floating button .mono", { hasText: /^medium$/ }).click();
    await expect.poll(async () => (await api("/v1/config")).auto.fast_effort).toBe("medium");
    await page.getByTestId("auto-smart-effort").click();
    await page.locator(".pop.floating button .mono", { hasText: /^high$/ }).click();
    await expect.poll(async () => (await api("/v1/config")).auto.smart_effort).toBe("high");
    await page.getByTestId("auto-fast-picker").click();
    await expect(page.locator(".pop.floating")).toContainText("Automatic");
    await page.keyboard.press("Escape");
    await page.getByTestId("auto-smart-picker").click();
    await page.locator(".pop.floating button", { hasText: "Default model" }).first().click();
    await page.getByTestId("auto-smart-picker").click();
    await page.locator(".pop.floating button .mono", { hasText: SMART }).first().click();
    await expect.poll(async () => (await api("/v1/config")).auto.smart).toBe(`lokal/${SMART}`);
    await shot(page, info, "settings-auto-efforts");
    // and back to automatic
    await page.getByTestId("auto-fast-effort").click();
    await page.getByTestId("auto-fast-effort-unset").click();
    await page.getByTestId("auto-smart-effort").click();
    await page.getByTestId("auto-smart-effort-unset").click();
    await page.getByTestId("auto-smart-picker").click();
    await page.locator(".pop.floating button", { hasText: "Default model" }).first().click();
    await expect
      .poll(async () => {
        const auto = (await api("/v1/config")).auto;
        return [auto.fast_effort, auto.smart_effort, auto.smart];
      })
      .toEqual(["", "", ""]);
    // a fixed default model takes the default out of Auto again
    await open(page, "#/settings/general");
    await page.getByTestId("default-model-picker").click();
    await page.locator(".pop.floating button .mono", { hasText: SMART }).first().click();
    await expect.poll(async () => (await api("/v1/config")).auto.default).toBe(false);
    // "New chats start in Auto" is the same setting, from its own page
    await open(page, "#/settings/auto");
    await page.getByTestId("auto-default").click();
    await expect.poll(async () => (await api("/v1/config")).auto.default).toBe(true);
  });

  test("a new chat starts in Auto: the picker, the switch, and a hand-over seen live", async ({ page }, info) => {
    await signIn(page);
    await open(page, "#/chat");
    const picker = page.getByTestId("model-picker");
    await expect(picker).toHaveText("Auto");
    const bar = page.getByTestId("auto-switch");
    await expect(bar).toBeVisible();
    await expect(bar).toHaveAttribute("data-pick", "auto");
    await shot(page, info, "new-chat-auto");
    await picker.click();
    await expect(page.getByTestId("model-picker-auto")).toContainText("hands hard messages to auto-smart");
    // the menu keeps inside the window, with a margin (its long line wraps on a phone)
    const menu = await page.locator(".pop.floating").boundingBox();
    expect(menu!.x + menu!.width).toBeLessThanOrEqual(page.viewportSize()!.width - 7.5);
    await shot(page, info, "chat-model-picker");
    await page.keyboard.press("Escape");
    await page.getByLabel("Message", { exact: true }).click();

    await forget();
    await say(page, "prove this hard thing slowly");
    // the fast model decided, and the smart model is working: the line, and who is writing
    const line = page.getByTestId("handover-row");
    await expect(line).toBeVisible();
    await expect(line).toContainText(`Handed to ${SMART}: a proof with a catch`);
    await expect(page.getByTestId("answer-model").last()).toContainText(SMART);
    await expect(page.getByText("Smart model:")).toBeVisible();
    chat = sessionId(page);
    await shot(page, info, "handed-over-live");
    await turnDone(page);
    // the hand-over is one line, not a tool row, and the smart model's answer is the answer
    await expect(page.getByText("hand_over")).toHaveCount(0);
    await expect(page.getByTestId("answer-role").last()).toHaveText("smart");
    await expect(page.getByTestId("ask-smart")).toHaveCount(0);
    const seen = await asked();
    expect(seen.map((r) => r.model)).toEqual([FAST, SMART]);
    expect(seen[0].hand_over).toBe(true);
    expect(seen[1].hand_over).toBe(false);
    // the session card says the chat is in Auto, and names the smart model under it
    if (!phone(info)) {
      await expect(page.getByTestId("session-model")).toHaveText("Auto");
      await expect(page.getByTestId("session-smart-model")).toHaveText(SMART);
    }
    await shot(page, info, "handed-over-done");
  });

  test("a fast answer says which model wrote it and can be asked again of the smart model", async ({ page }, info) => {
    await signIn(page);
    await open(page, `#/chat/${chat}`);
    await expect(page.getByTestId("handover-row")).toBeVisible();
    await forget();
    await say(page, "hello there");
    await expect(page.getByText("Fast model: hello there")).toBeVisible();
    await turnDone(page);
    await expect(page.getByTestId("answer-model").last()).toHaveText(FAST);
    await expect(page.getByTestId("answer-role").last()).toHaveText("fast");
    const again = page.getByTestId("ask-smart");
    await expect(again).toBeVisible();
    await expect(again).toHaveText("Ask the smart model instead");
    await shot(page, info, "fast-answer-ask-smart");
    await again.click();
    // Gary's own words are a small row, not a bubble of his; the smart model answers
    await expect(page.getByTestId("again-row")).toHaveText("Ask the smart model instead");
    await expect(page.getByText("Smart model: here is the careful answer").last()).toBeVisible();
    await turnDone(page);
    await expect(page.getByTestId("answer-model").last()).toHaveText(SMART);
    await expect(page.getByTestId("ask-smart")).toHaveCount(0);
    const seen = await asked();
    expect(seen.at(-1)?.model).toBe(SMART);
    await shot(page, info, "asked-again");
    // read from history after a reload it is the same page
    await page.reload();
    await expect(page.getByTestId("again-row")).toHaveCount(1);
    await expect(page.getByTestId("handover-row")).toHaveCount(1);
    await expect(page.getByTestId("answer-role")).toHaveCount(3);
    const roles = await page.getByTestId("answer-role").allTextContents();
    expect(roles).toEqual(["smart", "fast", "smart"]);
    const stored = (await api(`/v1/sessions/${chat}?messages=1`)).messages;
    expect(stored.some((m: any) => m.meta?.again === true && m.meta?.label === "Ask the smart model instead")).toBe(true);
    await shot(page, info, "history-after-reload");
  });

  test("the switch overrules Auto for one message, both ways, and goes back to Auto", async ({ page }, info) => {
    await signIn(page);
    await open(page, `#/chat/${chat}`);
    await expect(page.getByTestId("auto-switch")).toBeVisible();
    // under a finger the switch is as tall as the chips next to it
    if (phone(info)) {
      const size = await page.getByTestId("auto-pick-smart").boundingBox();
      expect(size!.height).toBeGreaterThanOrEqual(28);
    }
    const chosenAuto = await page.getByTestId("auto-pick-auto").evaluate((el) => getComputedStyle(el).color);
    // Smart: the fast model is not asked
    await forget();
    await page.getByTestId("auto-pick-smart").click();
    await expect(page.getByTestId("auto-switch")).toHaveAttribute("data-pick", "smart");
    // the chosen one reads the same under the pointer as Auto did (orange, not a dark label)
    const chosen = await page.getByTestId("auto-pick-smart").evaluate((el) => getComputedStyle(el).color);
    expect(chosen).toBe(chosenAuto);
    await shot(page, info, "switch-smart");
    await say(page, "what is two plus two");
    await expect(page.getByText("Smart model: here is the careful answer to 'what is two plus two'")).toBeVisible();
    await turnDone(page);
    const mark = page.getByTestId("route-mark").last();
    await expect(mark).toHaveText(`to ${SMART}`);
    await expect(page.getByTestId("auto-switch")).toHaveAttribute("data-pick", "auto");
    let seen = (await asked()).filter((r) => r.text.includes("two plus two"));
    expect(seen.map((r) => r.model)).toEqual([SMART]);
    // Fast: it answers itself, though it would have handed this over
    await forget();
    await page.getByTestId("auto-pick-fast").click();
    await shot(page, info, "switch-fast");
    await say(page, "a hard riddle");
    await expect(page.getByText("Fast model: I will answer it myself")).toBeVisible();
    await turnDone(page);
    await expect(page.getByTestId("route-mark").last()).toHaveText("kept fast");
    await expect(page.getByTestId("handover-row")).toHaveCount(1); // the earlier one only
    seen = (await asked()).filter((r) => r.text.includes("riddle"));
    expect(new Set(seen.map((r) => r.model))).toEqual(new Set([FAST]));
    await expect(page.getByTestId("auto-switch")).toHaveAttribute("data-pick", "auto");
    await shot(page, info, "kept-fast");
  });

  test("/smart and /fast in the box do the same, and the menu lists them", async ({ page }, info) => {
    await signIn(page);
    await open(page, `#/chat/${chat}`);
    const box = page.getByLabel("Message", { exact: true });
    await box.fill("/");
    const rows = page.getByTestId("slash-row");
    await expect(rows.filter({ hasText: "/smart" })).toHaveCount(1);
    await expect(rows.filter({ hasText: "/fast" })).toHaveCount(1);
    await shot(page, info, "slash-menu");
    await box.fill("");
    await forget();
    await say(page, "/smart explain the catch");
    await expect(page.getByText("Smart model: here is the careful answer to 'explain the catch'")).toBeVisible();
    await turnDone(page);
    // the message reads as it was stored: no command in it, a mark instead
    await expect(page.getByTestId("user-message").last()).toContainText("explain the catch");
    await expect(page.getByTestId("user-message").last()).not.toContainText("/smart");
    await expect(page.getByTestId("route-mark").last()).toHaveText(`to ${SMART}`);
    await forget();
    await say(page, "/fast a hard question");
    await expect(page.getByText("Fast model: I will answer it myself").last()).toBeVisible();
    await turnDone(page);
    await expect(page.getByTestId("route-mark").last()).toHaveText("kept fast");
    // a bare /smart asks the smart model about the last message
    await forget();
    await say(page, "/smart");
    await expect(page.getByTestId("again-row").last()).toBeVisible();
    await turnDone(page);
    expect((await asked()).at(-1)?.model).toBe(SMART);
  });

  test("a hand-over after the fast model has worked: its tool row stays, then the line", async ({ page }, info) => {
    await signIn(page);
    await open(page, `#/chat/${chat}`);
    await forget();
    await say(page, "look at this hard thing");
    await expect(page.getByTestId("handover-row").last()).toBeVisible();
    await turnDone(page);
    const block = lastAnswer(page);
    await expect(block.getByText("echo looked")).toBeVisible();
    await expect(block.getByTestId("handover-row")).toContainText(`Handed to ${SMART}`);
    // headed with the model that wrote the answer, and a smart one: the line says who handed it over
    await expect(block.getByTestId("answer-model")).toHaveText(SMART);
    await expect(block.getByTestId("answer-role")).toHaveText("smart");
    await expect(block.getByTestId("answered-by")).toHaveCount(0);
    await shot(page, info, "handed-over-after-tools");
  });

  test("picking a model in the chat takes it out of Auto, and Auto puts it back", async ({ page }) => {
    await signIn(page);
    await open(page, `#/chat/${chat}`);
    await expect(page.getByTestId("model-picker")).toHaveText("Auto");
    await page.getByTestId("model-picker").click();
    await page.locator(".pop.floating button .mono", { hasText: SMART }).first().click();
    await expect(page.getByTestId("model-picker")).toHaveText(SMART);
    await expect(page.getByTestId("auto-switch")).toHaveCount(0);
    await expect(page.getByTestId("answer-role")).toHaveCount(0);
    expect((await api(`/v1/sessions/${chat}`)).auto).toBe(false);
    await page.getByTestId("model-picker").click();
    await page.getByTestId("model-picker-auto").click();
    await expect(page.getByTestId("model-picker")).toHaveText("Auto");
    await expect(page.getByTestId("auto-switch")).toBeVisible();
    expect((await api(`/v1/sessions/${chat}`)).auto).toBe(true);
  });

  test("Home: Auto first in the model picker, and an agent whose chats start in Auto", async ({ page }, info) => {
    await patch({ auto: { default: true } });
    await signIn(page);
    if (!phone(info)) {
      await open(page, "#/");
      await expect(page.getByTestId("model-picker")).toHaveText("Auto");
      await page.getByTestId("model-picker").click();
      await expect(page.locator(".pop.floating button").first()).toHaveAttribute("data-testid", "model-picker-auto");
      await shot(page, info, "home-model-picker");
      await page.keyboard.press("Escape");
      await expect(page.getByTestId("auto-switch")).toBeVisible();
      // an agent's tile says Auto when its new chats start there (Merlin's own setting)
      await expect(page.getByTestId("agent-tile").filter({ hasText: "Merlin" })).toContainText("Auto");
      await shot(page, info, "home-auto");
    }
    // Settings > Agents: Merlin is in Auto in config.toml; Seneca is put in Auto here
    await open(page, "#/settings/agents");
    await page.getByTestId("agent-seneca").getByTestId("agent-edit").click();
    const picker = page.getByTestId("agent-model-picker");
    // Seneca follows the default, which is Auto now
    await expect(picker).toHaveText("Auto");
    await expect(page.getByTestId("agent-smart-picker")).toBeVisible();
    await page.getByTestId("agent-smart-picker").scrollIntoViewIfNeeded();
    await shot(page, info, "agent-form-auto");
    await picker.click();
    await page.locator(".pop.floating button .mono", { hasText: FAST }).first().click();
    await expect(picker).toHaveText(FAST);
    await expect(page.getByTestId("agent-smart-picker")).toHaveCount(0);
    await picker.click();
    await page.getByTestId("agent-model-picker-auto").click();
    await page.getByRole("button", { name: "Save" }).click();
    await expect.poll(async () => (await api("/v1/config")).agents.find((a: any) => a.id === "seneca").auto).toBe(true);
    await expect(page.getByTestId("agent-seneca")).toContainText("Auto");
    await expect(page.getByTestId("agent-merlin")).toContainText("Auto");
    await shot(page, info, "agents-list-auto");
    // a new chat with that agent starts in Auto, also when the default is not
    await patch({ auto: { default: false } });
    await open(page, "#/chat/@seneca");
    await expect(page.getByTestId("model-picker")).toHaveText("Auto");
    await expect(page.getByTestId("auto-switch")).toBeVisible();
    await open(page, "#/chat");
    await page.reload();
    await expect(page.getByTestId("model-picker")).toHaveText(SMART);
    await expect(page.getByTestId("auto-switch")).toHaveCount(0);
    await patch({ agents: { seneca: { auto: null } } });
  });

  test("Usage: the split by the fast and the smart model matches the daemon's numbers", async ({ page }, info) => {
    await signIn(page);
    await open(page, "#/");
    const card = page.getByTestId("auto-usage");
    await expect(card).toBeVisible();
    await card.scrollIntoViewIfNeeded();
    const week = (await api("/v1/usage")).auto.week;
    expect(week.turns).toBeGreaterThan(0);
    await expect(page.getByTestId("auto-fast")).toHaveText(String(week.routes.fast));
    await expect(page.getByTestId("auto-handed")).toContainText(String(week.routes.handed));
    await expect(page.getByTestId("auto-smart")).toContainText(String(week.routes.smart));
    await expect(page.getByTestId("auto-share")).toHaveText(`${Math.round((week.routes.fast / week.turns) * 100)}`);
    await expect(page.getByTestId("auto-fast-tokens")).toBeVisible();
    await shot(page, info, "usage-card");
    await page.getByTestId("auto-range-month").click();
    await expect(page.getByTestId("auto-usage")).toBeVisible();
    // and on Settings > Auto
    await open(page, "#/settings/auto");
    await expect(page.getByTestId("settings-auto").getByTestId("auto-usage")).toBeVisible();
    await page.getByTestId("settings-auto").getByTestId("auto-usage").scrollIntoViewIfNeeded();
    // the dots stay the dot chart's size on a wide page (STYLE.md: cells 6px)
    const dot = await page.getByTestId("settings-auto").locator(".autodots i").first().boundingBox();
    expect(dot!.width).toBeLessThanOrEqual(6.5);
    await shot(page, info, "settings-auto-usage");
  });

  test("a daemon without Auto (API 33): no trace of it anywhere", async ({ page }, info) => {
    // answered as an older daemon would: its API level, and none of the `auto` fields
    await page.route("**/v1/**", async (route) => {
      const url = route.request().url();
      if (/\/(turns|events|watch)\b/.test(url) || route.request().method() !== "GET") return route.continue();
      const response = await route.fetch();
      const type = response.headers()["content-type"] ?? "";
      if (!type.includes("json")) return route.fulfill({ response });
      const body = await response.json();
      const strip = (value: any, depth = 0): any => {
        if (Array.isArray(value)) return value.map((v) => strip(v, depth + 1));
        if (!value || typeof value !== "object") return value;
        const out: any = {};
        for (const [key, v] of Object.entries(value)) {
          if (key === "auto" || key === "auto_usage") continue;
          out[key] = strip(v, depth + 1);
        }
        return out;
      };
      const older = /\/v1\/health$/.test(url) ? { ...body, api: 33 } : strip(body);
      return route.fulfill({ response, json: older });
    });
    await signIn(page);
    await open(page, "#/");
    if (!phone(info)) {
      await expect(page.getByTestId("model-picker")).not.toHaveText("Auto");
      await page.getByTestId("model-picker").click();
      await expect(page.getByTestId("model-picker-auto")).toHaveCount(0);
      await expect(page.getByText("hands hard messages")).toHaveCount(0);
      await page.keyboard.press("Escape");
      await expect(page.getByTestId("auto-switch")).toHaveCount(0);
    }
    await expect(page.getByTestId("auto-usage")).toHaveCount(0);
    await open(page, "#/settings/general");
    await expect(page.getByTestId("settings-general")).toBeVisible();
    await expect(page.locator(".snav").getByText("Auto", { exact: true })).toHaveCount(0);
    await page.getByTestId("default-model-picker").click();
    await expect(page.getByTestId("default-model-picker-auto")).toHaveCount(0);
    await page.keyboard.press("Escape");
    await open(page, "#/settings/auto"); // an old link: the first page, not Auto
    await expect(page.getByTestId("settings-auto")).toHaveCount(0);
    await open(page, "#/settings/agents");
    await page.getByTestId("agent-merlin").getByTestId("agent-edit").click();
    await expect(page.getByTestId("agent-model-picker-auto")).toHaveCount(0);
    await expect(page.getByTestId("agent-smart-picker")).toHaveCount(0);
    // an Auto chat of the newer daemon, as an older one would send it: a chat like any other
    await open(page, `#/chat/${chat}`);
    await expect(page.getByTestId("model-picker")).not.toHaveText("Auto");
    await expect(page.getByTestId("auto-switch")).toHaveCount(0);
    await expect(page.getByTestId("answer-role")).toHaveCount(0);
    await expect(page.getByTestId("ask-smart")).toHaveCount(0);
    await page.getByLabel("Message", { exact: true }).fill("/");
    await expect(page.getByTestId("slash-row").filter({ hasText: "/smart" })).toHaveCount(0);
    await shot(page, info, "older-daemon-chat");
    await page.unrouteAll({ behavior: "ignoreErrors" });
  });
});
