/**
 * The composer's files and effort against the desk daemon, with real Haiku turns: effort picked
 * for a new chat is the session's, files come in by the button, by paste and by drag and drop,
 * show as chips that can be removed, go with the message, are still there when the session is
 * opened again, and the model reads the text in an image and answers about a small PDF.
 *
 *   GARY_E2E_URL / GARY_E2E_HOME   the desk daemon (a model that can see, such as Haiku)
 *   GARY_E2E_SHOTS                 where the PNGs go
 */

import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME
  ? readFileSync(join(HOME, "serve.token"), "utf8").trim()
  : (process.env.GARY_E2E_TOKEN ?? "");
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");
const FIXTURES = join(import.meta.dirname, "fixtures");

test.skip(!TOKEN, "set GARY_E2E_HOME (or GARY_E2E_TOKEN) to run against a real gary serve");
mkdirSync(SHOTS, { recursive: true });

async function connect(page: Page) {
  await page.goto("/");
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

async function api<T>(path: string): Promise<T> {
  const response = await fetch(URL + path, { headers: { Authorization: `Bearer ${TOKEN}` } });
  expect(response.status, path).toBe(200);
  return (await response.json()) as T;
}

/** Hand files to the page the way the system does: a DataTransfer with File objects. */
async function transfer(page: Page, files: { name: string; type: string }[]) {
  const payload = files.map((f) => ({ ...f, data: readFileSync(join(FIXTURES, f.name)).toString("base64") }));
  return page.evaluateHandle((list) => {
    const dt = new DataTransfer();
    for (const f of list) {
      const bytes = Uint8Array.from(atob(f.data), (c) => c.charCodeAt(0));
      dt.items.add(new File([bytes], f.name, { type: f.type }));
    }
    return dt;
  }, payload);
}

const lastAnswer = (page: Page) => page.locator(".m.gary").last();

test("files and effort in the composer, and the model reads an image and a PDF", async ({ page }) => {
  await connect(page);
  await page.goto("/#/chat");
  await page.getByTestId("new-chat").click();

  // effort next to the model, for a chat that does not exist yet
  await page.getByTestId("effort-picker").click();
  await page.locator(".pop.floating button", { hasText: /^low$/ }).click();
  await expect(page.getByTestId("effort-picker")).toHaveText(/low/);

  // the button: two files, one removed again
  await page.getByTestId("file-input").setInputFiles([join(FIXTURES, "word.png"), join(FIXTURES, "notes.md")]);
  const chips = page.getByTestId("pending-attachment");
  await expect(chips).toHaveCount(2);
  await expect(chips.first()).toHaveAttribute("data-state", "ready");
  await expect(chips.nth(1)).toHaveAttribute("data-state", "ready");
  await expect(chips.first().locator("img")).toBeVisible();
  await chips.nth(1).getByRole("button", { name: /Remove/ }).click();
  await expect(chips).toHaveCount(1);

  // paste: an image from the clipboard
  const pasted = await transfer(page, [{ name: "orange.png", type: "image/png" }]);
  await page.getByLabel("Message").evaluate((box, dt) => {
    box.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
  }, pasted);
  await expect(chips).toHaveCount(2);
  await expect(chips.nth(1)).toHaveAttribute("data-state", "ready");
  await chips.nth(1).getByRole("button", { name: /Remove/ }).click();

  // drag and drop onto the chat
  const dropped = await transfer(page, [{ name: "notes.md", type: "text/markdown" }]);
  const chat = page.locator("section.chat");
  await chat.dispatchEvent("dragenter", { dataTransfer: dropped });
  await expect(page.getByTestId("dropzone")).toBeVisible();
  await page.screenshot({ path: join(SHOTS, "attach-dropzone.png") });
  await chat.dispatchEvent("drop", { dataTransfer: dropped });
  await expect(page.getByTestId("dropzone")).toHaveCount(0);
  await expect(chips).toHaveCount(2);
  await expect(chips.nth(1)).toHaveAttribute("data-state", "ready");
  await page.locator(".composer").screenshot({ path: join(SHOTS, "attach-composer.png") });
  await chips.nth(1).getByRole("button", { name: /Remove/ }).click();
  await expect(chips).toHaveCount(1);

  // send: the image goes with the message, and the model reads the text in it
  await page.getByLabel("Message").fill("What is written in this image? Answer with exactly the text, nothing else.");
  await page.getByTestId("send").click();
  await expect(page).toHaveURL(/#\/chat\/./);
  const sent = page.getByTestId("user-message").first();
  await expect(sent.getByTestId("attachment")).toHaveCount(1);
  await expect(page.getByTestId("send")).toBeVisible({ timeout: 120_000 });
  await expect(lastAnswer(page)).toContainText(/PELICAN\s*4712/i, { timeout: 30_000 });
  const sessionId = decodeURIComponent(page.url().split("#/chat/")[1]);
  const detail = await api<{
    effort: string | null;
    messages: { role: string; content: { type: string; name?: string }[] }[];
  }>(`/v1/sessions/${encodeURIComponent(sessionId)}?messages=1`);
  expect(detail.effort).toBe("low");
  expect(detail.messages[0].content.some((b) => b.type === "attachment" && b.name === "word.png")).toBe(true);
  expect(JSON.stringify(detail.messages)).not.toContain("base64");

  // a PDF in the same session
  await page.getByTestId("file-input").setInputFiles(join(FIXTURES, "codeword.pdf"));
  await expect(chips.first()).toHaveAttribute("data-state", "ready");
  await page.getByLabel("Message").fill("What is the code word in the PDF? Answer with the code word only.");
  await page.getByTestId("send").click();
  await expect(page.getByTestId("send")).toBeVisible({ timeout: 120_000 });
  await expect(lastAnswer(page)).toContainText(/MARMALADE-58/i, { timeout: 30_000 });
  await page.locator(".feed").screenshot({ path: join(SHOTS, "attach-answers.png") });

  // opened again: the files are still there, the image as a picture fetched from the daemon
  await page.reload();
  const messages = page.getByTestId("user-message");
  await expect(messages).toHaveCount(2);
  await expect(messages.first().locator("img.att-img")).toBeVisible();
  await expect(messages.nth(1).getByTestId("attachment")).toHaveAttribute("data-kind", "pdf");
  await messages.first().getByTestId("attachment").click();
  await expect(page.locator(".lightbox img")).toBeVisible();
  await page.screenshot({ path: join(SHOTS, "attach-lightbox.png") });
  await page.keyboard.press("Escape");
  await expect(page.locator(".lightbox")).toHaveCount(0);
});
