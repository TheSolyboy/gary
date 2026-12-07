/**
 * Tool calls grouped like Claude Code, with one real multi-tool Haiku turn against the desk
 * daemon: while it runs, one group line with a spinner and a count that grows; an approval in
 * the middle keeps its buttons; when it is done the group folds to one summary line, a failed
 * call stays visible, and a click opens the rows. The stored session reads back the same way.
 *
 *   GARY_E2E_URL / GARY_E2E_HOME   the desk daemon
 *   GARY_E2E_SCRATCH               where the test makes its files (default: a temp dir)
 *   GARY_E2E_SHOTS                 where the PNGs go
 */

import { expect, test, type Page } from "@playwright/test";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME
  ? readFileSync(join(HOME, "serve.token"), "utf8").trim()
  : (process.env.GARY_E2E_TOKEN ?? "");
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");

test.skip(!TOKEN, "set GARY_E2E_HOME (or GARY_E2E_TOKEN) to run against a real gary serve");
mkdirSync(SHOTS, { recursive: true });

async function connect(page: Page) {
  await page.goto("/");
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

test("a real multi-tool turn shows as one group, live and then folded", async ({ page }) => {
  const base = process.env.GARY_E2E_SCRATCH ?? mkdtempSync(join(tmpdir(), "gary-groups-"));
  const dir = join(base, `groups-${Date.now()}`);
  mkdirSync(join(dir, "trash"), { recursive: true });
  writeFileSync(join(dir, "a.txt"), "alpha\n");
  writeFileSync(join(dir, "b.txt"), "bravo\n");

  await connect(page);
  await page.goto("/#/chat");
  await page.getByTestId("new-chat").click();
  await page
    .getByLabel("Message")
    .fill(
      `Use your tools one after another and write no text until all are done. ` +
        `1) terminal: \`echo one\`. 2) terminal: \`echo two\`. 3) read_file ${dir}/a.txt. ` +
        `4) read_file ${dir}/b.txt. 5) read_file ${dir}/missing.txt (it does not exist; go on). ` +
        `6) terminal: \`rm -rf ${dir}/trash\`. Then answer with one short sentence.`,
    );
  // every text the group line shows, recorded in the page as it changes
  await page.evaluate(() => {
    const texts: string[] = [];
    (window as unknown as { groupTexts: string[] }).groupTexts = texts;
    new MutationObserver(() => {
      const line = document.querySelector('[data-testid="tool-group-summary"]')?.textContent ?? "";
      if (line && texts[texts.length - 1] !== line) texts.push(line);
    }).observe(document.body, { subtree: true, childList: true, characterData: true });
  });
  await page.getByTestId("send").click();

  // live: one group line with a spinner, and the count grows
  const group = page.getByTestId("tool-group").first();
  await expect(group).toBeVisible({ timeout: 90_000 });
  const approve = page.getByTestId("approve");
  await expect(approve).toBeVisible({ timeout: 180_000 });
  await expect(group).toHaveAttribute("data-live", "1");
  const summaries = await page.evaluate(() => (window as unknown as { groupTexts: string[] }).groupTexts);
  // the approval is never hidden inside the group
  await expect(approve).toBeVisible();
  await expect(group).toHaveAttribute("aria-expanded", "false");
  await page.locator(".tools.grouped").first().screenshot({ path: join(SHOTS, "groups-live-approval.png") });
  // the line is live: what runs now after the count (fast calls can land in one frame, so the
  // count may jump straight to its total)
  expect(summaries.length).toBeGreaterThan(0);
  expect(summaries[summaries.length - 1]).toMatch(/· waiting for approval$/);
  await approve.click({ delay: 1600 }); // hold to approve

  // done: folded to the summary line; the failed read stays visible
  await expect(page.getByTestId("send")).toBeVisible({ timeout: 120_000 });
  await expect(group).toHaveAttribute("data-live", "0");
  const tools = page.locator(".tools.grouped").first();
  const summary = (await page.getByTestId("tool-group-summary").first().textContent()) ?? "";
  expect(summary).toMatch(/Ran 3 commands/);
  expect(summary).toMatch(/read 3 files/);
  const shownFolded = tools.getByTestId("tool-row");
  await expect(shownFolded).toHaveCount(1);
  await expect(shownFolded.first()).toHaveAttribute("data-status", "error");
  await expect(tools.locator(".tgf")).toHaveText("1 failed");
  await page.locator(".feed").screenshot({ path: join(SHOTS, "groups-folded.png") });

  // a click opens it: every row as before
  await group.click();
  await expect(group).toHaveAttribute("aria-expanded", "true");
  await expect(tools.getByTestId("tool-row")).toHaveCount(6);
  await tools.screenshot({ path: join(SHOTS, "groups-open.png") });
  expect(existsSync(join(dir, "trash"))).toBe(false);

  // the stored session reads back the same: folded, one failure showing
  await page.reload();
  const again = page.locator(".tools.grouped").first();
  await expect(again).toBeVisible();
  await expect(again.getByTestId("tool-row")).toHaveCount(1);
  expect(await page.getByTestId("tool-group-summary").first().textContent()).toMatch(/Ran 3 commands, read 3 files/);

  // the web UI's chat draws the same group (served by gary serve itself)
  const sessionId = decodeURIComponent(page.url().split("#/chat/")[1] ?? "");
  expect(sessionId).not.toBe("");
  const web = await page.context().newPage();
  await web.goto(URL + "/");
  await web.fill("#token", TOKEN);
  await web.getByRole("button", { name: "Sign in" }).click();
  await expect(web.getByTestId("sessions-table")).toBeVisible();
  await web.goto(`${URL}/#/chat/${encodeURIComponent(sessionId)}`);
  const ro = web.locator(".tools.grouped").first();
  await expect(ro).toBeVisible();
  await expect(web.getByTestId("tool-group-summary").first()).toHaveText(/Ran 3 commands, read 3 files/);
  await expect(ro.getByTestId("tool-row")).toHaveCount(1);
  await web.getByTestId("tool-group").first().click();
  await expect(ro.getByTestId("tool-row")).toHaveCount(6);
  await ro.screenshot({ path: join(SHOTS, "groups-web-open.png") });
  await web.close();
});
