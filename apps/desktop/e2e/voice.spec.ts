/**
 * Voice mode against a real daemon, a fake ElevenLabs and a fake model (no real calls): Chromium's
 * fake microphone plays a WAV this spec writes (something like speech, then quiet; it loops).
 * End of speech on that microphone, one whole spoken exchange (his words become his message, the
 * answer is asked for sentence by sentence while it still streams, then listening again), an
 * interrupt, an approval, a question answered by voice, each failure, voice off, no key, the
 * microphone refused, an insecure page, and the phone's width. Then voice's own model and
 * effort and "Voice may only read" (API 28): Settings > Voice, the model each kind of turn runs
 * on, a refused write, a hand-over to a subagent with its approval in the panel, and a Gary
 * without those settings. Pictures go to GARY_E2E_SHOTS.
 *
 *   python -m tests.fake_voice_model --port 7528
 *   python -m tests.fake_elevenlabs --port 7529 --audio      # needs ffmpeg
 *   GARY_VOICE_ELEVENLABS_URL=http://127.0.0.1:7529 GARY_HOME=<throwaway> gary serve
 *       # its config: model = "lokal/voice-test", [providers.lokal] type = "openai",
 *       # base_url = "http://127.0.0.1:7528/v1"; the fake also answers to "voice-fast", the voice
 *       # model the API 28 tests pick (GARY_E2E_MODEL says where the fake is)
 *   GARY_E2E_URL / GARY_E2E_HOME / GARY_E2E_SCRATCH   that daemon, and a folder to write in
 */

import { chromium, expect, test, type Browser, type Page } from "@playwright/test";
import { mkdirSync, readFileSync, writeFileSync, existsSync, rmSync } from "node:fs";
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

async function eleven(ask: Record<string, unknown> = {}): Promise<{ spoken: { text: string; at: number; language?: string }[]; uploads: unknown[] }> {
  if (Object.keys(ask).length) await fetch(`${ELEVEN}/_fake`, { method: "POST", body: JSON.stringify(ask) });
  return (await fetch(`${ELEVEN}/_fake`)).json();
}

type Asked = { text: string; voice: boolean; model: string; tools: number; at: number };

async function model(): Promise<{ asked: Asked[] }> {
  return (await fetch(`${MODEL}/_fake`)).json();
}

async function voiceOn(on = true, key: string | null = KEY) {
  expect((await api("PATCH", "/v1/config", { voice: { enabled: on } })).status).toBe(200);
  if (key) expect((await api("PUT", "/v1/config/secrets/ELEVENLABS_API_KEY", { value: key })).status).toBe(200);
  else await api("DELETE", "/v1/config/secrets/ELEVENLABS_API_KEY");
}

/** Voice's own settings (API 28): model, effort, read_only. */
async function voiceSettings(patch: Record<string, unknown>) {
  const answer = await api("PATCH", "/v1/config", { voice: patch });
  expect(answer.status, JSON.stringify(answer.data)).toBe(200);
}

// --- the browser --------------------------------------------------------------------------------

let browser: Browser | null = null;

/** A browser whose microphone plays `file` (allowed, or refused when `mic` is false). */
async function open(file: string, options: { mic?: boolean; secure?: boolean; width?: number; height?: number; video?: string; before?: (page: Page) => Promise<void> } = {}) {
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
  await page.addInitScript(() => {
    const log: string[] = [];
    const times: [string, number][] = [];
    (window as unknown as { phaseLog: string[] }).phaseLog = log;
    (window as unknown as { phaseTimes: [string, number][] }).phaseTimes = times;
    new MutationObserver(() => {
      const now = document.querySelector('[data-testid="voice-panel"]')?.getAttribute("data-phase") ?? "";
      if (now && now !== log[log.length - 1]) {
        log.push(now);
        times.push([now, Date.now()]);
      }
    }).observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-phase"] });
  });
  await options.before?.(page);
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

/** How far into the page's phase log each page has been read (see `waitPhase`). */
const read = new WeakMap<Page, number>();

/**
 * Wait for the panel to go through a phase, after the one the last wait saw. Every phase is logged
 * in the page, because the fake microphone loops and a phase such as listening can be over again
 * before a poll looks (looking at the current phase only made this flaky).
 */
async function waitPhase(page: Page, want: string, timeout = 20_000): Promise<number> {
  await expect
    .poll(
      async () => {
        const log: string[] = await page.evaluate(() => (window as unknown as { phaseLog?: string[] }).phaseLog ?? []);
        const at = log.indexOf(want, Math.min(read.get(page) ?? 0, log.length)); // a reload starts a new log
        if (at < 0) return false;
        read.set(page, at + 1);
        return true;
      },
      { timeout, intervals: [50, 100, 200] },
    )
    .toBe(true);
  return Date.now();
}

test.beforeAll(async () => {
  const fakes = await Promise.all([fetch(`${ELEVEN}/_fake`).catch(() => null), fetch(`${MODEL}/_fake`).catch(() => null)]);
  test.skip(!fakes.every((r) => r?.ok), "the voice fakes are not running (tests/fake_elevenlabs.py --audio, tests/fake_voice_model.py)");
  expect((await api("GET", "/v1/health")).data.api).toBeGreaterThanOrEqual(29);
  await voiceOn();
  await voiceSettings({ model: "", effort: "", read_only: true });
});

test.afterAll(async () => {
  await browser?.close();
  await eleven({ reset: true });
  await voiceOn();
  await voiceSettings({ model: "", effort: "", read_only: true });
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

/** Every phase the panel went through, with the time (ms) it began. */
async function phaseTimes(page: Page): Promise<[string, number][]> {
  return page.evaluate(() => (window as unknown as { phaseTimes?: [string, number][] }).phaseTimes ?? []);
}

/** The phase the panel was in at `ms`. */
function phaseAt(times: [string, number][], ms: number): string {
  let now = "";
  for (const [name, at] of times) if (at <= ms) now = name;
  return now;
}

test("a short answer is said before he is listened to again: the microphone never opens over Gary's words", async () => {
  // voice, third round, cause 2: the loop went to listening when the turn ended, while the
  // answer's only clip was still being fetched, and it then played over an open microphone
  // the clip as the fake streams it (4 KB every 40 ms), all at once, and all at once after 0.7 s
  // (a real provider sends a short clip in one or two pieces, after a moment)
  for (const [delay, first_wait] of [[0.04, 0], [0, 0], [0, 0.7]]) {
    await eleven({ reset: true, transcript: "hello", language: "eng", delay, first_wait });
    const page = await open(TALK());
    await page.getByTestId("voice-open").click();
    await waitPhase(page, "thinking", 10_000);
    await waitPhase(page, "listening", 30_000);
    await page.waitForTimeout(600);
    const times = await phaseTimes(page);
    const { spoken } = await eleven();
    const asked = spoken.filter((s) => s.text === "Hi there, I am listening.");
    expect(asked.length, JSON.stringify(spoken)).toBe(1);
    const at = asked[0].at * 1000;
    const thinking = times.find(([name]) => name === "thinking")![1];
    const after = times.filter(([, when]) => when > thinking);
    // when the clip was asked for, Gary was speaking, not listening
    expect(phaseAt(times, at), JSON.stringify(after)).toBe("speaking");
    // and the next listening came after the clip (about 1.5 s of audio here) had played
    const again = after.find(([name]) => name === "listening")![1];
    expect(again - at, JSON.stringify(after)).toBeGreaterThan(1000);
  }
  await eleven({ delay: 0.04, first_wait: 0 });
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
  // a spoken turn may only read unless that is switched off (the hand-over test below has the
  // reading-only case, where the subagent's approval is the one that matters)
  await voiceSettings({ read_only: false });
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
  await voiceSettings({ read_only: true });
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
  await page.route("**/v1/voice/transcribe*", (route) => route.abort());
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

// --- voice's own model, and what it may do (API 28) ---------------------------------------------

/** The session a chat page is on, from its address. */
const chatId = (page: Page) => /#\/chat\/([^/?]+)/.exec(page.url())?.[1] ?? "";

/** A page whose Gary answers as one below API 28: no voice model, effort or read_only. */
async function asOldGary(page: Page) {
  await page.route("**/v1/health", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), api: 27 } });
  });
  await page.route("**/v1/voice", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    // a bare /v1/voice answer is the settings themselves; keep its other keys
    for (const key of ["model", "effort", "read_only", "trace", "fast"]) delete body[key];
    await route.fulfill({ response, json: body });
  });
  await page.route("**/v1/config", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const response = await route.fetch();
    const body = await response.json();
    if (body.voice) for (const key of ["model", "effort", "read_only", "trace", "fast"]) delete body.voice[key];
    await route.fulfill({ response, json: body });
  });
}

test("Settings > Voice: the model, the effort and reading only, set on the page and kept by the daemon", async () => {
  await voiceSettings({ model: "", effort: "", read_only: true });
  const page = await open(SILENCE());
  await page.goto(`${APP}/#/settings/voice`);
  const modelPicker = page.getByTestId("voice-model-picker");
  const effortPicker = page.getByTestId("voice-effort-picker");
  const readOnly = page.getByTestId("voice-read-only");
  // API 29: nothing chosen is Automatic (a fast model of the chat's provider; this fake provider
  // has none, so the hint says it talks on its own model)
  await expect(modelPicker).toContainText("Automatic");
  await expect(effortPicker).toContainText("Automatic");
  await expect(page.getByText("has no small model Gary knows")).toBeVisible();
  await expect(readOnly).toHaveAttribute("aria-checked", "true");
  // the line under the switch says what it means and where harder jobs go
  await expect(page.getByText("Harder jobs go to a subagent on the chat's model")).toBeVisible();
  await page.screenshot({ path: join(SHOTS, "settings-voice-default.png"), fullPage: true });

  // the model: "Automatic" and "Same as the chat" first, then the providers' models
  await modelPicker.click();
  const items = await page.locator(".pop button").allTextContents();
  expect(items[0]).toMatch(/^Automatic/);
  expect(items[1]).toMatch(/^Same as the chat/);
  await page.locator(".pop button", { hasText: "voice-fast" }).click();
  await expect.poll(async () => (await api("GET", "/v1/voice")).data.model).toBe("lokal/voice-fast");
  await expect(modelPicker).toContainText("voice-fast");
  // the effort
  await effortPicker.click();
  expect((await page.locator(".pop button").allTextContents())[0]).toMatch(/^Automatic/);
  await page.locator(".pop button", { hasText: /^low$/ }).click();
  await expect.poll(async () => (await api("GET", "/v1/voice")).data.effort).toBe("low");
  await expect(effortPicker).toContainText("low");
  // reading only, off and on
  await readOnly.click();
  await expect.poll(async () => (await api("GET", "/v1/voice")).data.read_only).toBe(false);
  await expect(readOnly).toHaveAttribute("aria-checked", "false");
  await page.screenshot({ path: join(SHOTS, "settings-voice-own.png"), fullPage: true });
  await readOnly.click();
  await expect.poll(async () => (await api("GET", "/v1/voice")).data.read_only).toBe(true);
  // the same settings are in the config, and they survive a reload
  const config = (await api("GET", "/v1/config")).data.voice;
  expect(config).toMatchObject({ model: "lokal/voice-fast", effort: "low", read_only: true });
  await page.reload();
  await expect(page.getByTestId("voice-model-picker")).toContainText("voice-fast");
  await expect(page.getByTestId("voice-effort-picker")).toContainText("low");
  // "Same as the chat", then back to Automatic
  await page.getByTestId("voice-model-picker").click();
  await page.getByTestId("voice-model-chat").click();
  await expect.poll(async () => (await api("GET", "/v1/voice")).data.model).toBe("chat");
  await expect(page.getByTestId("voice-model-picker")).toContainText("Same as the chat");
  await page.getByTestId("voice-model-picker").click();
  await page.getByTestId("voice-model-auto").click();
  await page.getByTestId("voice-effort-picker").click();
  await page.getByTestId("voice-effort-picker-unset").click();
  await expect.poll(async () => (await api("GET", "/v1/voice")).data).toMatchObject({ model: "", effort: "" });
  await expect(page.getByTestId("voice-model-picker")).toContainText("Automatic");
  await expect(page.getByTestId("voice-effort-picker")).toContainText("Automatic");
  // a model the daemon refuses is said on the page, and nothing changes
  const bad = await api("PATCH", "/v1/config", { voice: { model: "nonsense" } });
  expect(bad.status).toBe(400);
});

test("a spoken turn runs on the voice model, a typed turn in the same chat on the chat's own", async () => {
  await voiceSettings({ model: "lokal/voice-fast", effort: "low", read_only: true });
  await eleven({ reset: true, transcript: "What is in the backup folder?" });
  const first = (await model()).asked.length;
  const page = await open(TALK());
  await page.getByTestId("voice-open").click();
  // the panel says who talks (and lets it be changed there), and that it may only read
  await expect(page.getByTestId("voice-panel-model")).toHaveText("voice-fast");
  await expect(page.getByTestId("voice-panel-effort")).toHaveText("low");
  await expect(page.getByTestId("voice-mode")).toHaveText("Reads only");
  await expect(page.getByTestId("voice-who")).toContainText("is talking");
  await waitPhase(page, "speaking", 30_000);
  await panel(page).screenshot({ path: join(SHOTS, "voice-who.png") });
  // while the answer streams, the header over it names the model that writes it: the voice
  // model's, not the chat's (the owner's complaint: it said the chat's model)
  await expect(page.getByTestId("answer-model").last()).toContainText("voice-fast");
  await expect(page.getByTestId("answer-model").last()).not.toContainText("voice-test");
  await expect(page.getByTestId("feed")).toContainText("Shall I do that?", { timeout: 30_000 });
  await waitPhase(page, "listening", 60_000);
  await page.getByTestId("voice-end").click();

  // a typed message in the same chat
  await page.getByLabel("Message").fill("Typed: what is in the other folder?");
  await page.getByTestId("send").click();
  await expect(page.getByTestId("send")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("feed")).toContainText("Typed: what is in the other folder?");

  // done: the spoken answer is headed with the voice model, the typed one with the chat's
  const heads = page.getByTestId("answer-model");
  await expect(heads).toHaveCount(2);
  await expect(heads.nth(0)).toHaveText("voice-fast");
  await expect(heads.nth(1)).toHaveText("voice-test");
  await expect(page.getByTestId("answered-by")).toHaveCount(0);
  await page.screenshot({ path: join(SHOTS, "answer-headers.png") });
  // and the same when the chat is opened again from history
  await page.reload();
  const again2 = page.getByTestId("answer-model");
  await expect(again2).toHaveCount(2);
  await expect(again2.nth(0)).toHaveText("voice-fast");
  await expect(again2.nth(1)).toHaveText("voice-test");

  const asked = (await model()).asked.slice(first).filter((a) => a.tools > 0);
  const spoken = asked.filter((a) => a.text.includes("backup folder"));
  const typed = asked.filter((a) => a.text.includes("Typed: what is"));
  expect(spoken.length).toBeGreaterThan(0);
  expect(typed.length).toBeGreaterThan(0);
  expect(spoken.every((a) => a.voice && a.model === "voice-fast"), JSON.stringify(spoken)).toBe(true);
  // reading only hides no tool from the model: it sees what a typed turn sees, and is refused when it tries
  expect(new Set(spoken.map((a) => a.tools))).toEqual(new Set(typed.map((a) => a.tools)));
  expect(typed.every((a) => !a.voice && a.model === "voice-test"), JSON.stringify(typed)).toBe(true);
  // the chat's own model is still the chat's
  const session = (await api("GET", `/v1/sessions/${chatId(page)}`)).data;
  expect(JSON.stringify(session)).toContain("lokal/voice-test");
  expect(session.model ?? session.session?.model).toBe("lokal/voice-test");

  // with no voice model of its own, the chat's runs a spoken turn too, and the panel says so
  await voiceSettings({ model: "", effort: "" });
  const next = (await model()).asked.length;
  await eleven({ reset: true, transcript: "What is in the backup folder?" });
  const again = await open(TALK());
  await again.getByTestId("voice-open").click();
  await expect(again.getByTestId("voice-panel-model")).toHaveText("voice-test");
  await expect(again.getByTestId("voice-who")).toContainText("the chat's own model");
  await waitPhase(again, "speaking", 30_000);
  const own = (await model()).asked.slice(next).filter((a) => a.tools > 0 && a.text.includes("backup folder"));
  expect(own.length).toBeGreaterThan(0);
  expect(own.every((a) => a.voice && a.model === "voice-test")).toBe(true);
});

test("a write is refused in a spoken turn: no approval, nothing written, the model says so; with reading only off it may", async () => {
  await voiceSettings({ model: "lokal/voice-fast", effort: "low", read_only: true });
  const file = join(SCRATCH, "voice-e2e-written.txt");
  rmSync(file, { force: true });
  await eleven({ reset: true, transcript: `Please write ${file}` });
  const page = await open(TALK());
  await page.getByTestId("voice-open").click();
  await expect(page.getByTestId("feed")).toContainText("I can only read while you talk, so I did not write it.", { timeout: 40_000 });
  await expect(page.getByTestId("voice-approval")).toHaveCount(0);
  expect(existsSync(file)).toBe(false);
  // the step is an ordinary failed row, and the refusal is what the model was told
  await waitPhase(page, "listening", 40_000);
  await page.screenshot({ path: join(SHOTS, "voice-refused.png") });
  const told = JSON.stringify((await api("GET", `/v1/sessions/${chatId(page)}?messages=1`)).data);
  expect(told).toContain("Refused: this is a spoken turn");
  expect((await eleven()).spoken.map((s) => s.text).join(" ")).toContain("I can only read while you talk");

  // reading only off: the same spoken request is a typed turn's, on the voice model
  await voiceSettings({ read_only: false });
  await eleven({ reset: true, transcript: `Please write ${file}` });
  const open2 = await open(TALK());
  await open2.getByTestId("voice-open").click();
  await expect(open2.getByTestId("voice-mode")).toHaveText("May change things");
  // it is not refused: the write either asks for an approval on screen or is done
  await expect.poll(async () => existsSync(file) || (await open2.getByTestId("voice-approval").count()) > 0, { timeout: 40_000 }).toBe(true);
  await open2.screenshot({ path: join(SHOTS, "voice-may-change.png") });
  await expect(open2.getByTestId("feed")).not.toContainText("Refused");
  expect((await eleven()).spoken.map((s) => s.text).join(" ")).not.toContain("I can only read while you talk");
  if (!existsSync(file)) await open2.getByTestId("voice-deny").click();
  rmSync(file, { force: true });
  await voiceSettings({ read_only: true });
});

test("a hand-over: the panel says a subagent works, on which model and for what; its approval is answered there", async () => {
  await voiceSettings({ model: "lokal/voice-fast", effort: "low", read_only: true });
  const folder = join(SCRATCH, "voice-e2e-handed");
  mkdirSync(join(folder, "inside"), { recursive: true });
  await eleven({ reset: true, transcript: `Please tidy ${folder}` });
  const first = (await model()).asked.length;
  const page = await open(TALK());
  await page.getByTestId("voice-open").click();
  // the voice model hands it over, and says so first
  const helper = page.getByTestId("voice-helper");
  await expect(helper).toBeVisible({ timeout: 40_000 });
  await expect(helper).toContainText("A subagent is working");
  await expect(helper).toContainText("on voice-test"); // the chat's own model, not the voice model
  await expect(helper).toContainText(`delete ${folder.toLowerCase()}`);
  await expect.poll(async () => (await eleven()).spoken.map((s) => s.text).join(" ")).toContain("I will hand that to a helper.");
  // the subagent's command needs an approval: on screen, in the panel, with its name, never by voice
  await waitPhase(page, "waiting", 30_000);
  const card = page.getByTestId("voice-approval");
  await expect(card).toBeVisible();
  await expect(card).toContainText("from tidy");
  await expect(card).toContainText(`rm -rf ${folder.toLowerCase()}`);
  await expect(helper).toBeVisible();
  await page.screenshot({ path: join(SHOTS, "voice-handover.png") });
  expect(existsSync(folder)).toBe(true);
  // the transcript's own row for the subagent is reachable from the panel
  await page.getByTestId("voice-helper-show").click();
  await expect(page.getByTestId("subagent")).toBeVisible();
  await expect(page.getByTestId("open-subagent")).toBeVisible();
  await page.getByTestId("voice-approve").click({ delay: 1600 });
  await expect(card).toHaveCount(0, { timeout: 10_000 });
  await expect(page.getByTestId("feed")).toContainText("The helper is done. The folder is gone.", { timeout: 30_000 });
  await expect(helper).toHaveCount(0);
  await waitPhase(page, "listening", 40_000);
  expect(existsSync(folder)).toBe(false);
  await expect.poll(async () => (await eleven()).spoken.map((s) => s.text).join(" "), { timeout: 10_000 }).toContain("The helper is done.");

  // who ran what: the voice model talked on voice-fast, the subagent on the chat's model with every tool
  const asked = (await model()).asked.slice(first).filter((a) => a.tools > 0);
  const parent = asked.filter((a) => a.voice);
  const child = asked.filter((a) => !a.voice && a.text.startsWith("delete "));
  expect(parent.length).toBeGreaterThanOrEqual(2);
  expect(parent.every((a) => a.model === "voice-fast")).toBe(true);
  expect(child.length).toBeGreaterThanOrEqual(2);
  expect(child.every((a) => a.model === "voice-test")).toBe(true);
  // a subagent has the tools of a typed turn (it cannot hand over again, so not quite every one)
  expect(Math.min(...child.map((a) => a.tools))).toBeGreaterThan(10);
});

test("a Gary below API 28: the settings are explained, and the panel names the model without claiming anything", async () => {
  await voiceSettings({ model: "", effort: "", read_only: true });
  const page = await open(SILENCE(), { before: asOldGary });
  await page.goto(`${APP}/#/settings/voice`);
  await expect(page.getByTestId("voice-who-old")).toContainText("older than API level 28");
  await expect(page.getByTestId("voice-model-picker")).toHaveCount(0);
  await expect(page.getByTestId("voice-read-only")).toHaveCount(0);
  await page.screenshot({ path: join(SHOTS, "settings-voice-old.png"), fullPage: true });
  await page.goto(`${APP}/#/chat`);
  await page.getByTestId("voice-open").click();
  await waitPhase(page, "listening");
  await expect(page.getByTestId("voice-model")).toHaveText("voice-test");
  await expect(page.getByTestId("voice-mode")).toHaveCount(0);
});

test("Settings > Voice and the panel at the phone's width", async () => {
  await voiceSettings({ model: "lokal/voice-fast", effort: "low", read_only: true });
  const page = await open(SILENCE(), { width: 390, height: 844 });
  await page.goto(`${APP}/#/settings/voice`);
  await expect(page.getByTestId("voice-model-picker")).toContainText("voice-fast");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.getByTestId("voice-read-only").scrollIntoViewIfNeeded();
  await page.screenshot({ path: join(SHOTS, "settings-voice-phone.png") });
  await page.goto(`${APP}/#/chat`);
  await page.getByTestId("voice-open").click();
  await waitPhase(page, "listening");
  const box = (await panel(page).boundingBox())!;
  expect(box.x + box.width).toBeLessThanOrEqual(390);
  await expect(page.getByTestId("voice-panel-model")).toBeVisible();
  await expect(page.getByTestId("voice-mode")).toBeVisible();
  await page.screenshot({ path: join(SHOTS, "voice-who-phone.png") });
  await voiceSettings({ model: "", effort: "" });
});

// --- voice, third round (API 29) ----------------------------------------------------------------

test("the moment Gary has said his answer he listens: next steps after it do not keep voice mode waiting", async () => {
  // cause 1: the model answers, then offers a next step; asked again after it, the fake model
  // would wait 3 s and say nothing. A spoken turn ends with its answer, so it is never asked.
  await voiceSettings({ model: "", effort: "", read_only: true });
  await eleven({ reset: true, transcript: "Please offer cheese" });
  const first = (await model()).asked.length;
  const page = await open(TALK());
  await page.getByTestId("voice-open").click();
  await waitPhase(page, "thinking", 10_000);
  await waitPhase(page, "speaking", 20_000);
  await waitPhase(page, "listening", 20_000);
  const times = await phaseTimes(page);
  const { spoken } = await eleven();
  expect(spoken.map((s) => s.text)).toEqual(["Milk is on the list."]);
  const asked = spoken[0].at * 1000;
  const thinking = times.find(([name]) => name === "thinking")![1];
  const again = times.filter(([name, when]) => name === "listening" && when > thinking)[0][1];
  // the clip is about 1.2 s; listening follows it, not 3 s more of a turn that was over
  console.log(`next steps: listening ${Math.round(again - asked)} ms after the clip was asked for; ${JSON.stringify(times.filter(([, when]) => when >= thinking))}`);
  expect(again - asked, JSON.stringify(times)).toBeLessThan(2800);
  expect(times.filter(([, when]) => when > thinking).map(([name]) => name)).toEqual(["speaking", "listening"]);
  const requests = (await model()).asked.slice(first).filter((a) => a.tools > 0);
  expect(requests).toHaveLength(1);
  // and no buttons under the spoken answer
  await expect(page.getByTestId("feed")).toContainText("Milk is on the list.");
  await expect(page.getByTestId("next-steps")).toHaveCount(0);
});

test("the language he was heard in reaches the model and the voice", async () => {
  await voiceSettings({ model: "", effort: "", read_only: true });
  // a sentence: a word or two is not believed to be in the language it was guessed in (e5cc00d)
  await eleven({ reset: true, transcript: "Hei, hva ligger i backup-mappen?", language: "nor" });
  const first = (await model()).asked.length;
  const page = await open(TALK());
  await page.getByTestId("voice-open").click();
  await waitPhase(page, "speaking", 20_000);
  await waitPhase(page, "listening", 20_000);
  const told = (await model()).asked.slice(first).filter((a) => a.tools > 0);
  expect(told[0]).toMatchObject({ voice: true, language: "Norwegian" });
  const { spoken } = await eleven();
  expect(spoken.length).toBeGreaterThan(0);
  expect(spoken.every((s) => s.language === "no"), JSON.stringify(spoken)).toBe(true);
  // stored with the message, for the next turns
  const stored = (await api("GET", `/v1/sessions/${chatId(page)}?messages=1`)).data.messages[0];
  expect(stored.meta).toMatchObject({ voice: true, language: "no" });
  await eleven({ language: "nor" });
});

test("the voice model and effort are changed right in the voice panel, and kept by the daemon", async () => {
  await voiceSettings({ model: "", effort: "", read_only: true });
  await eleven({ reset: true, transcript: "" });
  const page = await open(SILENCE());
  await page.getByTestId("voice-open").click();
  await expect(page.getByTestId("voice-panel-model")).toHaveText("voice-test");
  await page.getByTestId("voice-panel-model").click();
  await page.locator(".pop button", { hasText: "voice-fast" }).click();
  await expect.poll(async () => (await api("GET", "/v1/voice")).data.model).toBe("lokal/voice-fast");
  await expect(page.getByTestId("voice-panel-model")).toHaveText("voice-fast");
  await page.getByTestId("voice-panel-effort").click();
  await page.locator(".pop button", { hasText: /^high$/ }).click();
  await expect.poll(async () => (await api("GET", "/v1/voice")).data.effort).toBe("high");
  await expect(page.getByTestId("voice-panel-effort")).toHaveText("high");
  await panel(page).screenshot({ path: join(SHOTS, "voice-panel-pick.png") });
  // back to Automatic from the panel
  await page.getByTestId("voice-panel-model").click();
  await page.getByTestId("voice-model-auto").click();
  await expect.poll(async () => (await api("GET", "/v1/voice")).data.model).toBe("");
  await voiceSettings({ model: "", effort: "", read_only: true });
});

test("voice mode keeps its trace on Gary: phases, timings and levels, no words; off keeps nothing", async () => {
  await voiceSettings({ model: "", effort: "", read_only: true, trace: true });
  await eleven({ reset: true, transcript: "hello", language: "eng" });
  const page = await open(TALK());
  await page.getByTestId("voice-open").click();
  await waitPhase(page, "speaking", 20_000);
  await waitPhase(page, "listening", 20_000);
  await page.getByTestId("voice-end").click();
  const listed = await expect.poll(async () => (await api("GET", "/v1/voice/traces")).data.traces.length, { timeout: 10_000 }).toBeGreaterThan(0);
  void listed;
  const newest = (await api("GET", "/v1/voice/traces")).data.traces[0].id;
  const lines = readFileSync(join(HOME!, "cache", "voice-traces", `${newest}.jsonl`), "utf8")
    .trim()
    .split("\n")
    .map((line) => JSON.parse(line));
  const kinds = new Set(lines.map((l) => l.kind));
  for (const kind of ["trace", "open", "phase", "speech_start", "speech_end", "transcribe", "send", "speak_asked", "speak", "clip", "played", "turn_ended", "close"]) {
    expect(kinds.has(kind), `${kind} in ${[...kinds].join(", ")}`).toBe(true);
  }
  const phases = lines.filter((l) => l.kind === "phase").map((l) => l.to);
  expect(phases.slice(0, 6)).toEqual(["opening", "listening", "hearing", "sending", "thinking", "speaking"]);
  const raw = readFileSync(join(HOME!, "cache", "voice-traces", `${newest}.jsonl`), "utf8");
  expect(raw).not.toContain("hello");
  expect(raw).not.toContain("Hi there");
  // Settings > Voice turns it off, and then nothing is kept
  await page.goto(`${APP}/#/settings/voice`);
  await page.getByTestId("voice-trace").click();
  await expect.poll(async () => (await api("GET", "/v1/voice")).data.trace).toBe(false);
  const before = (await api("GET", "/v1/voice/traces")).data.traces.length;
  const again = await open(TALK());
  await again.getByTestId("voice-open").click();
  await waitPhase(again, "listening", 20_000);
  await again.getByTestId("voice-end").click();
  await again.waitForTimeout(1000);
  expect((await api("GET", "/v1/voice/traces")).data.traces.length).toBe(before);
  await voiceSettings({ trace: true });
});

// --- voice, fourth round: hearing him on a real phone ------------------------------------------

/** A steady hiss and hum (a fan, a phone whose gain rose), rising from the room to `level` over
 * `rise` seconds and staying there. */
function hum(seconds: number, level: number, rise = 0.4): number[] {
  let s = 7;
  const random = () => ((s = (Math.imul(s, 1103515245) + 12345) >>> 0) / 4294967296);
  return Array.from({ length: Math.round(seconds * RATE) }, (_, i) => {
    const t = i / RATE;
    const gain = Math.min(1, t / rise);
    const tone = 0.6 * Math.sin(2 * Math.PI * 100 * t) + 0.3 * Math.sin(2 * Math.PI * 200 * t);
    return Math.max(0.0015, gain * level) * (tone + (random() - 0.5) * 0.8);
  });
}

/** He talks (the end at 4.0 s, as TALK), and the room gets about 30 dB louder as he stops and
 * stays so for 14 s. */
const LOUDER = () => wav("louder", [quiet(1.2), speech(1.2, 1), quiet(0.6), speech(1.0, 2), hum(14, 0.05)]);
/** The trace at 12116: a faint sound, then his sentence starting 3 s after it, while the faint
 * sound is still being turned into text (it ends a second or two after the sound: the browser's
 * gain control stretches its tail; and takes 1.5 s). */
const FAINT_THEN_TALK = () =>
  wav("faint-then-talk", [quiet(1.5), speech(0.45, 4, 0.012), quiet(3.0), speech(2.2, 5), quiet(9)]);
/** A long sentence (8 s), for Send now. */
const LONG = () => wav("long", [quiet(1.2), speech(8, 6), quiet(4)]);

test("the room gets louder as he stops: the message still ends about a second after him", async () => {
  // voice round four, fault 1: on his phone the message never ended (27 s in hearing)
  await eleven({ reset: true, transcript: "What is the weather in Haugesund right now?" });
  const page = await open(LOUDER());
  await page.getByTestId("voice-open").click();
  await waitPhase(page, "listening");
  const listening = Date.now();
  await waitPhase(page, "sending", 15_000);
  const sending = Date.now();
  // the speech ends 4.0 s after the microphone opened; the hum (from then on, 14 s of it) does
  // not keep the message open
  const after = (sending - listening) / 1000;
  expect(after, `sent ${after} s after the microphone opened`).toBeLessThan(4.0 + 2.6);
  expect(after).toBeGreaterThan(4.6);
  await waitPhase(page, "thinking", 10_000);
  await expect(page.getByTestId("feed")).toContainText("Haugesund");
  await page.getByTestId("voice-end").click();
});

test("his sentence that starts while a faint sound is being sent is heard and sent, and the empty one costs nothing", async () => {
  // voice round four, fault 2: the microphone was deaf while a clip was turned into text
  await eleven({ reset: true, transcripts: ["", "What is the weather in Haugesund right now?"], stt_wait: 1.5 });
  const asked = (await model()).asked.length;
  const page = await open(FAINT_THEN_TALK());
  await page.getByTestId("voice-open").click();
  await waitPhase(page, "thinking", 20_000);
  const log: string[] = await page.evaluate(() => (window as unknown as { phaseLog: string[] }).phaseLog);
  const before = log.slice(0, log.indexOf("thinking") + 1);
  // the faint sound went, and he was heard while it was on its way: sending, hearing, sending
  expect(before.slice(-5), before.join(" > ")).toEqual(["hearing", "sending", "hearing", "sending", "thinking"]);
  // no "I did not catch that" for the faint sound, and his words went as his message
  await expect(page.getByTestId("voice-note")).toHaveCount(0);
  const told = (await model()).asked.slice(asked).filter((a) => a.text.includes("Haugesund"));
  expect(told.length).toBe(1);
  const { uploads } = (await eleven()) as unknown as { uploads: { file: { size: number; content_type: string }; keyterms?: string[]; model_id: string; at: number }[] };
  expect(uploads).toHaveLength(2);
  // the second clip holds his whole sentence and the moment before it was noticed: 16 kHz WAV,
  // 32 KB a second, at least 0.6 s of lead and 2.2 s of speech
  expect(uploads[1].file.content_type).toBe("audio/wav");
  expect(uploads[1].file.size).toBeGreaterThan(32_000 * 2.6);
  // scribe_v2 with the key terms (this home's names: Gary)
  expect(uploads[1].model_id).toBe("scribe_v2");
  expect(uploads[1].keyterms).toEqual(["Gary"]);
  await page.getByTestId("voice-end").click();
});

test("while he is heard, Send now sends what was heard at once", async () => {
  await eleven({ reset: true, transcript: "Wake me at half past six" });
  const page = await open(LONG());
  await page.getByTestId("voice-open").click();
  await waitPhase(page, "hearing", 8000);
  await page.waitForTimeout(1500);
  await expect(page.getByTestId("voice-send")).toBeVisible();
  await panel(page).screenshot({ path: join(SHOTS, "voice-send-now.png") });
  const tapped = Date.now();
  await page.getByTestId("voice-send").click();
  await waitPhase(page, "sending", 2000);
  expect(Date.now() - tapped).toBeLessThan(1500);
  await waitPhase(page, "thinking", 10_000);
  // sent while he was still talking (the sentence runs 8 s)
  expect((await eleven()).uploads).toHaveLength(1);
  await page.getByTestId("voice-end").click();
});

test("Settings > Voice: the hearing model, key terms with this home's names, kept recordings kept and deleted", async () => {
  expect((await api("GET", "/v1/health")).data.api).toBeGreaterThanOrEqual(31);
  await voiceSettings({ key_terms: [], keep_clips: false });
  const page = await open(SILENCE());
  await page.goto(`${APP}/#/settings/voice`);
  await expect(page.getByTestId("voice-stt-model")).toHaveValue("scribe_v2");
  await expect(page.getByTestId("voice-stt-model").locator("option")).toHaveText(["Scribe v2", "Scribe v3"]);
  await page.getByTestId("voice-key-terms").fill("Haugesund, Karmøy");
  await page.getByTestId("voice-key-terms-save").click();
  await expect.poll(async () => (await api("GET", "/v1/voice")).data.key_terms).toEqual(["Haugesund", "Karmøy"]);
  await expect(page.getByText("Gary also sends Gary by itself.")).toBeVisible();
  await page.getByTestId("voice-keep-clips").click();
  await expect.poll(async () => (await api("GET", "/v1/voice")).data.keep_clips).toBe(true);
  await page.getByTestId("voice-key-terms").scrollIntoViewIfNeeded();
  await page.screenshot({ path: join(SHOTS, "settings-voice-hearing.png"), fullPage: false });
  // a spoken message: kept with what it was heard as and the trace it belongs to
  await eleven({ reset: true, transcript: "What is in the backup folder?" });
  const talk = await open(TALK());
  await talk.getByTestId("voice-open").click();
  await waitPhase(talk, "thinking", 15_000);
  await talk.getByTestId("voice-end").click();
  const uploads = (await eleven()).uploads as { keyterms?: string[] }[];
  expect(uploads[0].keyterms).toEqual(["Haugesund", "Karmøy", "Gary"]);
  const clips = (await api("GET", "/v1/voice/clips")).data;
  expect(clips.on).toBe(true);
  expect(clips.clips.length).toBeGreaterThan(0);
  const meta = JSON.parse(readFileSync(join(HOME!, "cache", "voice-clips", `${clips.clips[0].name}.json`), "utf8"));
  expect(meta.heard).toBe("What is in the backup folder?");
  expect(meta.type).toBe("audio/wav");
  expect(meta.trace).toMatch(/^[a-z0-9-]{6,}$/);
  expect((await api("GET", "/v1/voice/traces")).data.traces.map((t: { id: string }) => t.id)).toContain(meta.trace);
  // off: all of them deleted (open() closed the first page's browser)
  await talk.goto(`${APP}/#/settings/voice`);
  await talk.getByTestId("voice-keep-clips").click();
  await expect.poll(async () => (await api("GET", "/v1/voice/clips")).data.clips.length).toBe(0);
  expect(existsSync(join(HOME!, "cache", "voice-clips"))).toBe(false);
  await voiceSettings({ key_terms: [], keep_clips: false });
});

test("the trace says what the microphone did: the detector's settings, a level line about once a second", async () => {
  await eleven({ reset: true, transcript: "hello", language: "eng" });
  const page = await open(LOUDER());
  await page.getByTestId("voice-open").click();
  await waitPhase(page, "thinking", 15_000);
  await page.getByTestId("voice-end").click();
  await page.waitForTimeout(500);
  const newest = (await api("GET", "/v1/voice/traces")).data.traces[0].id;
  const lines = readFileSync(join(HOME!, "cache", "voice-traces", `${newest}.jsonl`), "utf8")
    .trim()
    .split("\n")
    .map((line) => JSON.parse(line));
  const ending = lines.find((l) => l.kind === "ending");
  const more = lines.find((l) => l.kind === "ending_more");
  expect(ending.over_floor_db).toBe(13);
  expect(more.lead_ms).toBe(600);
  const levels = lines.filter((l) => l.kind === "level" && l.speaking);
  expect(levels.length).toBeGreaterThanOrEqual(2);
  for (const key of ["db", "floor", "voice", "speech_ms", "quiet_ms", "phase"]) expect(levels[0]).toHaveProperty(key);
  const end = lines.find((l) => l.kind === "speech_end");
  expect(end.voice).toBeGreaterThan(end.floor + 8);
});
