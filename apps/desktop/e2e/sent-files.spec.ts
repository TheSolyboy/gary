/**
 * Files Gary sends with send_file (API 22): a video and an audio file play in the chat, a zip
 * shows its name and size, and every file has a download button. Runs against a throwaway
 * daemon whose home may be written (a session and its files are put straight into it).
 *
 *   GARY_E2E_URL / GARY_E2E_HOME   the daemon
 *   GARY_E2E_FILM / GARY_E2E_TONE  a small .mp4 and .mp3 (ffmpeg makes them)
 *   GARY_E2E_WEB=1                 the web UI the daemon serves (cookie), not the app build
 */

import { expect, test, type Page } from "@playwright/test";
import { copyFileSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { randomBytes } from "node:crypto";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const FILM = process.env.GARY_E2E_FILM ?? "";
const TONE = process.env.GARY_E2E_TONE ?? "";
const WEB = process.env.GARY_E2E_WEB === "1";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");

test.skip(!TOKEN || !HOME || !FILM || !TONE, "set GARY_E2E_HOME, GARY_E2E_FILM and GARY_E2E_TONE");

interface Block {
  type: "attachment";
  id: string;
  name: string;
  media_type: string;
  size: number;
  kind: string;
}

/** A file in the session's uploads, as send_file leaves it. */
function stored(session: string, source: string | Buffer, name: string, mediaType: string, kind: string): Block {
  const id = randomBytes(8).toString("hex");
  const folder = join(HOME!, "uploads", session, id);
  mkdirSync(folder, { recursive: true });
  if (typeof source === "string") copyFileSync(source, join(folder, name));
  else writeFileSync(join(folder, name), source);
  const size = statSync(join(folder, name)).size;
  const meta = { id, name, media_type: mediaType, size, kind, created_at: Date.now() / 1000 };
  writeFileSync(join(folder, "meta.json"), JSON.stringify(meta));
  return { type: "attachment", id, name, media_type: mediaType, size, kind };
}

function seed(): string {
  const id = `20991231-0000${Math.floor(Math.random() * 90 + 10)}-sf${Math.floor(Math.random() * 9)}`;
  const files = [
    stored(id, FILM, "film.mp4", "video/mp4", "video"),
    stored(id, TONE, "tone.mp3", "audio/mpeg", "audio"),
    stored(id, Buffer.concat([Buffer.from("PK\x03\x04"), Buffer.alloc(2000)]), "bundle.zip", "application/zip", "file"),
  ];
  const db = new DatabaseSync(join(HOME!, "gary.db"));
  const now = Date.now() / 1000;
  db.prepare(
    "INSERT INTO sessions (id, profile, title, model, cwd, created_at, updated_at) VALUES (?, 'default', 'sent files e2e', 'claude/claude-haiku-5-5', '', ?, ?)",
  ).run(id, now, now);
  const add = db.prepare("INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)");
  add.run(id, "user", JSON.stringify([{ type: "text", text: "send me the files" }]), now);
  const calls = files.map((f, i) => ({ type: "tool_use", id: `tu${i}`, name: "send_file", input: { path: f.name } }));
  add.run(id, "assistant", JSON.stringify(calls), now);
  add.run(
    id,
    "user",
    JSON.stringify(
      files.map((f, i) => ({
        type: "tool_result",
        tool_use_id: `tu${i}`,
        content: [{ type: "text", text: `Sent ${f.name}` }, f],
      })),
    ),
    now,
  );
  add.run(id, "assistant", JSON.stringify([{ type: "text", text: "Here they are." }]), now);
  db.close();
  return id;
}

async function signIn(page: Page) {
  if (WEB) {
    await page.goto(URL + "/");
    await page.fill("#token", TOKEN);
    await page.getByRole("button", { name: "Sign in" }).click();
  } else {
    await page.goto("/");
    await page.fill("#url", URL);
    await page.fill("#token", TOKEN);
    await page.getByRole("button", { name: "Connect" }).click();
  }
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

test("a video, audio and any file Gary sends: players and a download button on each", async ({ page }) => {
  const id = seed();
  try {
    await signIn(page);
    await page.goto(`${WEB ? URL + "/" : "/"}#/chat/${id}`);
    const cards = page.locator('[data-testid="attachment"]');
    await expect(cards).toHaveCount(3);
    const video = page.locator('[data-kind="video"]');
    const audio = page.locator('[data-kind="audio"]');
    if (!WEB) {
      // the app fetches the file on a click, then plays it
      await video.getByTestId("sent-load").click();
      await audio.getByTestId("sent-load").click();
    }
    await expect(video.locator("video")).toBeVisible();
    await expect(audio.locator("audio")).toBeAttached();
    // the video can be read: its length is known
    await expect
      .poll(() => video.locator("video").evaluate((v: HTMLVideoElement) => v.duration), { timeout: 15_000 })
      .toBeGreaterThan(1.5);
    await expect(page.locator('[data-kind="file"]')).toContainText("bundle.zip");
    // every file has a download button
    for (const card of await cards.all()) await expect(card.getByTestId("save-image")).toBeVisible();
    if (WEB) {
      const link = page.locator('[data-kind="file"]').getByTestId("save-image");
      await expect(link).toHaveAttribute("href", /\?download=1$/);
      const download = page.waitForEvent("download");
      await link.click();
      expect((await download).suggestedFilename()).toBe("bundle.zip");
    }
    await page.locator(".atts.from-gary").first().screenshot({ path: join(SHOTS, `sent-files${WEB ? "-web" : ""}.png`) });
  } finally {
    await fetch(`${URL}/v1/sessions/${id}`, { method: "DELETE", headers: { Authorization: `Bearer ${TOKEN}` } });
  }
});
