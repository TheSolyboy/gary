/**
 * Settings > Channels against a real gary serve whose Telegram channel points at a fake Bot API
 * (`python -m tests.fake_telegram`, with `[channels.telegram] api_url` set to it): a token is set
 * (write-only), an allow-list saved, the channel switched on and shown connected under the bot's
 * name, a test message sent, and a message from the allowed user answered by a real Haiku turn.
 * Everything is switched off and the token removed at the end.
 *
 *   GARY_E2E_URL / GARY_E2E_HOME   a daemon whose config may be changed
 *   GARY_E2E_TELEGRAM              the fake Bot API, e.g. http://127.0.0.1:7530
 *   GARY_E2E_SHOTS                 where the PNGs go
 */

import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const FAKE = process.env.GARY_E2E_TELEGRAM;
const TOKEN = HOME ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");

test.skip(!TOKEN || !FAKE, "set GARY_E2E_HOME and GARY_E2E_TELEGRAM (a fake Bot API)");
mkdirSync(SHOTS, { recursive: true });

async function api<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(URL + path, {
    method,
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return (await response.json()) as T;
}

const sent = async () =>
  ((await (await fetch(`${FAKE}/_sent`)).json()) as { sent: { chat_id: string | number; text: string }[] }).sent;

async function connect(page: Page) {
  await page.goto("/");
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

test("channels: Telegram set up from Settings, connected, tested, and answering", async ({ page }) => {
  try {
    await connect(page);
    await page.goto("/#/settings/channels");
    const card = page.getByTestId("channel-telegram");
    await expect(card.getByTestId("channel-status")).toHaveText("off");
    // off: only the switch, no controls that would do nothing
    await expect(card.getByTestId("channel-off")).toBeVisible();
    await expect(card.getByTestId("channel-allow")).toHaveCount(0);
    await card.getByTestId("channel-enabled").click();
    await expect(card.getByTestId("channel-status")).toHaveText("needs a token");

    // the token: write-only
    const key = card.getByTestId("secret-GARY_TELEGRAM_TOKEN");
    await key.getByTestId("secret-edit").click();
    await key.locator("input").fill("123456:fake-e2e-token");
    await key.getByRole("button", { name: "Save" }).click();
    await expect(key.getByTestId("secret-state")).toHaveText("set");
    expect(JSON.stringify(await api("GET", "/v1/config"))).not.toContain("fake-e2e-token");

    await card.getByTestId("channel-allow").fill("111");
    await card.getByRole("button", { name: "Save" }).click();
    await expect(card.getByTestId("channel-allow")).toHaveValue("111");
    await expect(card.getByTestId("channel-status")).toHaveText("connected as @gary_test_bot", { timeout: 20_000 });

    await card.getByTestId("channel-test").click();
    await expect(card.getByTestId("channel-test-result")).toHaveText("Sent to 111.");
    expect((await sent()).some((m) => String(m.chat_id) === "111" && m.text.includes("test"))).toBe(true);
    await card.screenshot({ path: join(SHOTS, "channels-telegram.png") });

    // a message from the allowed user gets a real answer
    await fetch(`${FAKE}/_push`, {
      method: "POST",
      body: JSON.stringify({
        message: { message_id: 5, from: { id: 111 }, chat: { id: 111 }, text: "Answer with exactly one word: pong" },
      }),
    });
    await expect
      .poll(async () => (await sent()).filter((m) => /pong/i.test(m.text)).length, { timeout: 90_000 })
      .toBeGreaterThan(0);
    // and someone not on the list gets nothing
    const before = (await sent()).length;
    await fetch(`${FAKE}/_push`, {
      method: "POST",
      body: JSON.stringify({ message: { message_id: 6, from: { id: 222 }, chat: { id: 222 }, text: "hello?" } }),
    });
    await page.waitForTimeout(3000);
    expect((await sent()).length).toBe(before);
    await page.getByTestId("settings-channels").screenshot({ path: join(SHOTS, "channels-section.png") });
  } finally {
    await api("PATCH", "/v1/config", { channels: { telegram: { enabled: false, allow: [] } } });
    await api("DELETE", "/v1/config/secrets/GARY_TELEGRAM_TOKEN");
  }
});
