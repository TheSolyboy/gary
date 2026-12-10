/**
 * Voice mode against a real daemon, a fake ElevenLabs and a fake model (no real calls): Chromium's
 * fake microphone plays a WAV this spec writes (something like speech, then quiet; it loops).
 * End of speech on that microphone, one whole spoken exchange (his words become his message, the
 * answer is asked for sentence by sentence while it still streams, then listening again), an
 * interrupt, an approval, a question answered by voice, each failure, voice off, no key, the
 * microphone refused, an insecure page, and the phone's width. Pictures go to GARY_E2E_SHOTS.
 *
 *   python -m tests.fake_voice_model --port 7528
 *   python -m tests.fake_elevenlabs --port 7529 --audio      # needs ffmpeg
 *   GARY_VOICE_ELEVENLABS_URL=http://127.0.0.1:7529 GARY_HOME=<throwaway> gary serve
 *       # its config: model = "lokal/voice-test", [providers.lokal] type = "openai",
 *       # base_url = "http://127.0.0.1:7528/v1"
 *   GARY_E2E_URL / GARY_E2E_HOME / GARY_E2E_SCRATCH   that daemon, and a folder to write in
 */

import { chromium, expect, test, type Browser, type Page } from "@playwright/test";
import { mkdirSync, readFileSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const APP = (process.env.GARY_E2E_APP ?? "http://127.0.0.1:1420").replace(/\/$/, "");
const ELEVEN = process.env.GARY_E2E_ELEVENLABS ?? "http://127.0.0.1:7529";
const MODEL = process.env.GARY_E2E_MODEL ?? "http://127.0.0.1:7528";
const SCRATCH = process.env.GARY_E2E_SCRATCH ?? tmpdir();
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");
const KEY = "test-key-not-a-secret"; // the fake's, not a real key

test.skip(!TOKEN || !HOME, "set GARY_E2E_HOME to a throwaway Gary home and run the voice fakes");
test.describe.configure({ mode: "serial" });
mkdirSync(SHOTS, { recursive: true });

// --- the fake microphone ------------------------------------------------------------------------

const RATE = 48000;

/** Something like speech: a voiced tone with overtones in syllables, at `loud`. */
function speech(seconds: number, seed: number, loud = 0.25): number[] {
  let s = seed;
  const random = () => ((s = (Math.imul(s, 1103515245) + 12345) >>> 0) / 4294967296);
  const out: number[] = [];
  let phase = 0;
  let syllable = 0;
  let left = 0;
  for (let i = 0; i < seconds * RATE; i++) {
    const t = i / RATE;
    if (left <= 0) {
      const gap = random() < 0.25 ? 0.15 + random() * 0.15 : 0.03 + random() * 0.05;
      syllable = 0.12 + random() * 0.14;
      left = (syllable + gap) * RATE;
    }
    const at = syllable * RATE - left;
    left--;
    const env = at >= 0 && at < syllable * RATE ? Math.sin((Math.PI * (syllable * RATE - left)) / (syllable * RATE)) ** 0.7 : 0;
    phase += (2 * Math.PI * 140 * (1 + 0.08 * Math.sin(2 * Math.PI * 0.9 * t))) / RATE;
    const tone = Math.sin(phase) + 0.6 * Math.sin(2 * phase) + 0.45 * Math.sin(3 * phase) + 0.25 * Math.sin(5 * phase) + 0.12 * Math.sin(8 * phase);
    out.push(((tone / 2.5) * Math.max(0, env) + (random() - 0.5) * 0.04 * env) * loud);
  }
  return out;
}

const quiet = (seconds: number) => Array.from({ length: Math.round(seconds * RATE) }, (_, i) => Math.sin(i * 12.9898) * 0.0015);

function wav(name: string, parts: number[][]): string {
  const samples = parts.flat();
  const data = Buffer.alloc(44 + samples.length * 2);
  data.write("RIFF", 0);
  data.writeUInt32LE(36 + samples.length * 2, 4);
  data.write("WAVEfmt ", 8);
  data.writeUInt32LE(16, 16);
  data.writeUInt16LE(1, 20);
  data.writeUInt16LE(1, 22);
  data.writeUInt32LE(RATE, 24);
  data.writeUInt32LE(RATE * 2, 28);
  data.writeUInt16LE(2, 32);
  data.writeUInt16LE(16, 34);
  data.write("data", 36);
  data.writeUInt32LE(samples.length * 2, 40);
  samples.forEach((v, i) => data.writeInt16LE(Math.round(Math.max(-1, Math.min(1, v)) * 32767), 44 + i * 2));
  const path = join(SCRATCH, `voice-e2e-${name}.wav`);
  writeFileSync(path, data);
  return path;
}

/** 1.2 s quiet, 1.2 s speech, a 0.6 s pause, 1 s speech (it ends at 4.0 s), 7 s quiet. */
const TALK = () => wav("talk", [quiet(1.2), speech(1.2, 1), quiet(0.6), speech(1.0, 2), quiet(7)]);
const COUGH = () => wav("cough", [quiet(1.5), speech(0.15, 3, 0.4), quiet(8)]);
const SILENCE = () => wav("quiet", [quiet(10)]);

// --- the daemon and the fakes -------------------------------------------------------------------

async function api(method: string, path: string, body?: unknown): Promise<{ status: number; data: any }> {
  const response = await fetch(URL + path, {
    method,
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await response.text();
  return { status: response.status, data: text ? JSON.parse(text) : null };
}

async function eleven(ask: Record<string, unknown> = {}): Promise<{ spoken: { text: string; at: number }[]; uploads: unknown[] }> {
  if (Object.keys(ask).length) await fetch(`${ELEVEN}/_fake`, { method: "POST", body: JSON.stringify(ask) });
  return (await fetch(`${ELEVEN}/_fake`)).json();
}

async function model(): Promise<{ asked: { text: string; voice: boolean; at: number }[] }> {
  return (await fetch(`${MODEL}/_fake`)).json();
}

async function voiceOn(on = true, key: string | null = KEY) {
  expect((await api("PATCH", "/v1/config", { voice: { enabled: on } })).status).toBe(200);
  if (key) expect((await api("PUT", "/v1/config/secrets/ELEVENLABS_API_KEY", { value: key })).status).toBe(200);
  else await api("DELETE", "/v1/config/secrets/ELEVENLABS_API_KEY");
}

// --- the browser --------------------------------------------------------------------------------

let browser: Browser | null = null;

/** A browser whose microphone plays `file` (allowed, or refused when `mic` is false). */
async function open(file: string, options: { mic?: boolean; secure?: boolean; width?: number; height?: number; video?: string } = {}) {
  const { mic = true, secure = true, width = 1440, height = 900 } = options;
  await browser?.close();
  browser = await chromium.launch({
    args: [
      "--use-fake-device-for-media-stream",
      // the browser's own prompt answered yes, or no
      mic ? "--use-fake-ui-for-media-stream" : "--use-fake-ui-for-media-stream=deny",
      `--use-file-for-fake-audio-capture=${file}`,
    ],
  });
  const context = await browser.newContext({
    viewport: { width, height },
    deviceScaleFactor: 1,
    permissions: mic ? ["microphone"] : [],
    ...(options.video ? { recordVideo: { dir: options.video, size: { width, height } } } : {}),
  });
  const page = await context.newPage();
  if (!secure) {
    // a page on plain http at a LAN address: the browser gives it no microphone
    await page.addInitScript(() => Object.defineProperty(window, "isSecureContext", { get: () => false }));
  }
  await page.goto(APP);
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
  await page.goto(`${APP}/#/chat`);
  await expect(page.getByTestId("voice-open")).toBeVisible();
  return page;
}

const panel = (page: Page) => page.getByTestId("voice-panel");
const phase = (page: Page) => panel(page).getAttribute("data-phase");

async function waitPhase(page: Page, want: string, timeout = 20_000): Promise<number> {
  await expect(panel(page)).toHaveAttribute("data-phase", want, { timeout });
  return Date.now();
}

test.beforeAll(async () => {
  const fakes = await Promise.all([fetch(`${ELEVEN}/_fake`).catch(() => null), fetch(`${MODEL}/_fake`).catch(() => null)]);
  test.skip(!fakes.every((r) => r?.ok), "the voice fakes are not running (tests/fake_elevenlabs.py --audio, tests/fake_voice_model.py)");
  expect((await api("GET", "/v1/health")).data.api).toBeGreaterThanOrEqual(26);
  await voiceOn();
});

test.afterAll(async () => {
  await browser?.close();
  await eleven({ reset: true });
  await voiceOn();
});

test("end of speech: a pause is not the end, the end comes about a second after, silence and a cough are never sent", async () => {
  await eleven({ reset: true, transcript: "What is in the backup folder?" });
  const page = await open(TALK());
  // every phase the panel goes through, with the time, kept in the page (some last a moment)
  await page.evaluate(() => {
    const seen: [string, number][] = [];
    (window as unknown as { phases: [string, number][] }).phases = seen;
    new MutationObserver(() => {
      const now = document.querySelector('[data-testid="voice-panel"]')?.getAttribute("data-phase") ?? "";
      if (now && now !== seen[seen.length - 1]?.[0]) seen.push([now, performance.now()]);
    }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-phase"] });
  });
  await page.getByTestId("voice-open").click();
  await waitPhase(page, "thinking", 12_000);
  const phases = await page.evaluate(() => (window as unknown as { phases: [string, number][] }).phases);
  const at = (name: string) => phases.find(([p]) => p === name)?.[1] ?? NaN;
  expect(phases.map(([p]) => p).slice(-4)).toEqual(["listening", "hearing", "sending", "thinking"]);
  // the speech ends 4.0 s into the file (which starts with the microphone): sent a little over a
  // second later, and the 0.6 s pause inside it did not end it
  const after = (at("sending") - at("listening")) / 1000;
  expect(after).toBeGreaterThan(4.6);
  expect(after).toBeLessThan(6.3);
  const heard = await eleven();
  expect(heard.uploads).toHaveLength(1);
  await page.getByTestId("voice-end").click();

  for (const [name, file] of [
    ["silence", SILENCE()],
    ["a cough", COUGH()],
  ] as const) {
    await eleven({ reset: true });
    const quietPage = await open(file);
    await quietPage.getByTestId("voice-open").click();
    await waitPhase(quietPage, "listening");
    await quietPage.waitForTimeout(6000);
    expect(await phase(quietPage), name).toBe("listening");
    expect((await eleven()).uploads, `${name} is never sent`).toHaveLength(0);
  }
});

test("one whole spoken exchange: heard, sent as his message, read aloud while it streams, listening again", async () => {
  await eleven({ reset: true, transcript: "What is in the backup folder?" });
  const asked = (await model()).asked.length;
  const page = await open(TALK());
  await page.getByTestId("voice-open").click();
  await waitPhase(page, "listening");
  await panel(page).screenshot({ path: join(SHOTS, "voice-listening.png") });
  await waitPhase(page, "hearing", 4000);
  await panel(page).screenshot({ path: join(SHOTS, "voice-hearing.png") });
  await waitPhase(page, "thinking", 10_000);
  // his words are his message in the chat
  await expect(page.getByTestId("feed")).toContainText("What is in the backup folder?");
  await expect(page.getByTestId("voice-heard")).toHaveText("What is in the backup folder?");
  await waitPhase(page, "speaking");
  await page.screenshot({ path: join(SHOTS, "voice-speaking.png") });
  // the answer finishes streaming while Gary is already talking
  await expect(page.getByTestId("feed")).toContainText("Shall I do that?", { timeout: 30_000 });
  const streamed = Date.now();
  await waitPhase(page, "listening", 60_000);
  await page.screenshot({ path: join(SHOTS, "voice-again.png") });

  const told = (await model()).asked.slice(asked).filter((a) => a.text.includes("backup folder"));
  expect(told[0].voice, "the message went with voice: true").toBe(true);
  const { spoken } = await eleven();
  expect(spoken.length).toBeGreaterThanOrEqual(3);
  expect(spoken[0].text).toBe("The backup folder holds three things.");
  expect(spoken[0].at * 1000, "the first sentence was asked for before the answer was complete").toBeLessThan(streamed - 3000);
  const said = spoken.map((s) => s.text).join(" ");
  expect(said).toContain("There is code on screen.");
  expect(said).not.toContain("du -sh");
  expect(said).not.toMatch(/[`*#|]/);
  expect(said).toContain("Shall I do that?");
});

test("interrupt: a tap stops him at once and listens; Esc stops him, Esc again leaves and the chat stays", async () => {
  await eleven({ reset: true, transcript: "What is in the backup folder?" });
  const page = await open(TALK());
  await page.getByTestId("voice-open").click();
  await waitPhase(page, "speaking", 20_000);
  await page.waitForTimeout(800);
  await page.getByTestId("voice-stage").click();
  const stopped = Date.now();
  await waitPhase(page, "listening", 1500);
  expect(Date.now() - stopped).toBeLessThan(1500);
  // nothing more is asked for after the tap
  const asked = (await eleven()).spoken.length;
  await page.waitForTimeout(1500);
  expect((await eleven()).spoken.length).toBe(asked);

  // talk again (the microphone's file loops), then Esc while he speaks, and Esc again
  await waitPhase(page, "speaking", 30_000);
  await page.keyboard.press("Escape");
  await waitPhase(page, "listening", 1500);
  await page.keyboard.press("Escape");
  await expect(panel(page)).toHaveCount(0);
  await expect(page.getByTestId("voice-open")).toBeVisible();
  await expect(page.getByTestId("feed")).toContainText("What is in the backup folder?");
});

test("an approval: on screen by the visualizer, one spoken line, no listening until it is answered by hand", async () => {
  const folder = join(SCRATCH, "voice-e2e-old");
  mkdirSync(join(folder, "inside"), { recursive: true });
  await eleven({ reset: true, transcript: `Please delete ${folder}` });
  const page = await open(TALK());
  await page.getByTestId("voice-open").click();
  await waitPhase(page, "waiting", 30_000);
  const card = page.getByTestId("voice-approval");
  await expect(card).toBeVisible();
  await expect(card).toContainText(`rm -rf ${folder}`);
  await page.screenshot({ path: join(SHOTS, "voice-approval.png") });
  await expect.poll(async () => (await eleven()).spoken.map((s) => s.text)).toContain("I need your approval on screen.");
  // the microphone's file loops: nothing is heard while waiting
  await page.waitForTimeout(6000);
  expect((await eleven()).uploads).toHaveLength(1);
  expect(existsSync(folder)).toBe(true);
  await page.getByTestId("voice-approve").click({ delay: 1600 });
  await expect(card).toHaveCount(0, { timeout: 10_000 });
  await expect(page.getByTestId("feed")).toContainText("Done. The folder is gone.", { timeout: 20_000 });
  await waitPhase(page, "listening", 30_000);
  expect(existsSync(folder)).toBe(false);
  expect((await eleven()).spoken.map((s) => s.text).join(" ")).toContain("Done. The folder is gone.");
});

test("a question is read out and answered by voice", async () => {
  await eleven({ reset: true, transcript: "Please choose a drink for me" });
  const page = await open(TALK());
  await page.getByTestId("voice-open").click();
  await expect.poll(async () => (await eleven()).spoken.map((s) => s.text), { timeout: 30_000 }).toContain("Tea or coffee? Tea, or Coffee.");
  await eleven({ transcript: "Coffee" });
  await waitPhase(page, "listening", 20_000);
  await expect(page.getByTestId("voice-state")).toHaveText("Listening for your answer");
  // his spoken answer goes as the typed answer would, and the turn goes on with it
  await expect(page.getByTestId("question")).toContainText("Coffee", { timeout: 30_000 });
  await expect(page.getByTestId("feed")).toContainText("Coffee. Good choice.", { timeout: 30_000 });
});

test("failures: the key refused, speech not understood, the provider down mid-answer, the connection lost", async () => {
  // the key refused (and out of credits is the same 409 with its own words)
  await eleven({ reset: true, fail: { stt: [401, { code: "invalid_api_key", message: "no" }] } });
  let page = await open(TALK());
  await page.getByTestId("voice-open").click();
  await expect(page.getByTestId("voice-failure")).toHaveAttribute("data-kind", "voice", { timeout: 15_000 });
  await expect(page.getByTestId("voice-failure")).toContainText("did not accept the API key");
  await expect(page.getByTestId("voice-settings")).toBeVisible();
  await panel(page).screenshot({ path: join(SHOTS, "voice-failed-key.png") });

  // nothing understood: says so, listens again
  await eleven({ reset: true, transcript: "" });
  page = await open(TALK());
  await page.getByTestId("voice-open").click();
  await expect(page.getByTestId("voice-note")).toHaveText("I did not catch that. Say it again.", { timeout: 15_000 });
  expect(await phase(page)).toBe("listening");

  // the provider down mid-answer: the text stays on screen, nothing more is said, listening after
  await eleven({ reset: true, transcript: "What is in the backup folder?", fail_after: 2 });
  page = await open(TALK());
  await page.getByTestId("voice-open").click();
  await expect(page.getByTestId("voice-note")).toHaveText("Gary could not be read aloud. The answer is on screen.", { timeout: 30_000 });
  await expect(page.getByTestId("feed")).toContainText("Shall I do that?", { timeout: 30_000 });
  await waitPhase(page, "listening", 20_000);
  await eleven({ fail_after: null });

  // the connection lost while sending what he said
  await eleven({ reset: true, transcript: "Hello" });
  page = await open(TALK());
  await page.route("**/v1/voice/transcribe", (route) => route.abort());
  await page.getByTestId("voice-open").click();
  await expect(page.getByTestId("voice-failure")).toHaveAttribute("data-kind", "connection", { timeout: 15_000 });
  await expect(page.getByTestId("voice-retry")).toBeVisible();
  await panel(page).screenshot({ path: join(SHOTS, "voice-failed-connection.png") });
});

test("voice off, and no key: the button stays and says so, with the way to Settings > Voice", async () => {
  await voiceOn(false);
  let page = await open(SILENCE());
  await page.getByTestId("voice-open").click();
  await expect(page.getByTestId("voice-why")).toContainText("Voice is off.");
  await page.getByTestId("voice-why-settings").click();
  await expect(page).toHaveURL(/#\/settings\/voice/);
  await expect(page.getByTestId("feature-off")).toBeVisible();

  await voiceOn(true, null);
  page = await open(SILENCE());
  await page.getByTestId("voice-open").click();
  await expect(page.getByTestId("voice-why")).toContainText("needs an ElevenLabs key");
  await page.screenshot({ path: join(SHOTS, "voice-no-key.png") });
  await voiceOn();
});

test("the microphone refused, and an insecure page, each say exactly what is wrong", async () => {
  await eleven({ reset: true });
  let page = await open(SILENCE(), { mic: false });
  await page.getByTestId("voice-open").click();
  await expect(page.getByTestId("voice-failure")).toHaveAttribute("data-kind", "mic-refused");
  await expect(page.getByTestId("voice-failure")).toContainText("The microphone is blocked.");

  page = await open(SILENCE(), { secure: false });
  await page.getByTestId("voice-open").click();
  await expect(page.getByTestId("voice-why")).toContainText("This page has no microphone");
  await expect(page.getByTestId("voice-why")).toContainText("https");
  await expect(page.getByTestId("voice-why-settings")).toHaveCount(0);
});

test("the phone's width", async () => {
  await eleven({ reset: true, transcript: "What is in the backup folder?" });
  const page = await open(TALK(), { width: 390, height: 844 });
  await page.getByTestId("voice-open").click();
  await waitPhase(page, "speaking", 30_000);
  const box = (await panel(page).boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(390);
  await expect(page.getByTestId("voice-end")).toBeVisible();
  await page.screenshot({ path: join(SHOTS, "voice-phone.png") });
});
