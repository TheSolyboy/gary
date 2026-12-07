/**
 * The app against a real gary serve and a real model, with a screenshot of every screen.
 *
 *   GARY_E2E_URL=http://127.0.0.1:7517 GARY_E2E_HOME=/path/to/gary/home npx playwright test
 *
 * One chat turn runs a harmless command and asks for approval to delete a folder this test
 * makes in GARY_E2E_SCRATCH (default: a temp dir). Keep the model cheap, such as Haiku.
 */

import { expect, test, type Page } from "@playwright/test";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");
const TOKEN = HOME ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : process.env.GARY_E2E_TOKEN ?? "";

test.skip(!TOKEN, "set GARY_E2E_HOME (or GARY_E2E_TOKEN) to run against a real gary serve");

mkdirSync(SHOTS, { recursive: true });

async function shot(page: Page, name: string) {
  await page.waitForTimeout(400); // let the blur and fonts settle
  await page.screenshot({ path: join(SHOTS, `${name}.png`) });
}

async function connect(page: Page) {
  await page.goto("/");
  await expect(page.getByTestId("connect")).toBeVisible();
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

test("connection screen: empty, wrong token, server down, and connected", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("connect")).toBeVisible();
  await page.fill("#url", URL);
  await shot(page, "01-connect");

  await page.fill("#token", "not-the-token");
  await page.getByRole("button", { name: "Test" }).click();
  await expect(page.getByTestId("connect-result")).toContainText("The token is wrong");
  await shot(page, "02-connect-wrong-token");

  await page.fill("#url", "http://127.0.0.1:9");
  await page.getByRole("button", { name: "Test" }).click();
  await expect(page.getByTestId("connect-result")).toContainText("does not answer");

  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Test" }).click();
  await expect(page.getByTestId("connect-result")).toContainText("answers");
  await shot(page, "03-connect-ok");
});

test("home shows real data", async ({ page }) => {
  await connect(page);
  await expect(page.getByTestId("usage-card")).toContainText("tokens");
  await expect(page.getByTestId("status-card")).toContainText("MCP");
  // no sidebar: the icon rail is the navigation, with the selected screen marked
  await expect(page.locator(".side")).toHaveCount(0);
  const rail = page.locator(".rail");
  for (const label of ["Home", "Chat", "Jobs", "Skills", "Memory", "Settings"]) {
    await expect(rail.getByRole("button", { name: label, exact: true })).toBeVisible();
  }
  await expect(rail.getByRole("button", { name: "Home", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );
  await shot(page, "04-home");

  // the chat screen has its own session list, with search and New chat
  await rail.getByRole("button", { name: "Chat", exact: true }).click();
  const pane = page.getByTestId("session-pane");
  await expect(pane).toBeVisible();
  await expect(pane.locator(".srow").first()).toBeVisible();
  await pane.getByLabel("Search sessions").fill("zzzz-no-session-has-this");
  await expect(pane).toContainText("No session matches.");
  await pane.getByLabel("Search sessions").fill("");
  await pane.locator(".srow").first().click();
  await expect(page).toHaveURL(/#\/chat\/.+/);
  await expect(pane.locator(".srow.sel")).toHaveCount(1);
  await shot(page, "04b-chat-list");

  // Ctrl K jumps to a screen
  await page.keyboard.press("Control+k");
  await expect(page.getByTestId("palette")).toBeVisible();
  await page.keyboard.type("skil");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#\/skills/);
  await expect(page.getByTestId("palette")).toHaveCount(0);
});

test("a real turn with a tool call and an approval, attached again after a reload", async ({ page }) => {
  const scratch = process.env.GARY_E2E_SCRATCH ?? mkdtempSync(join(tmpdir(), "gary-e2e-"));
  const junk = join(scratch, "junk");
  mkdirSync(junk, { recursive: true });
  writeFileSync(join(junk, "note.txt"), "safe to delete\n");
  writeFileSync(join(scratch, "keep.txt"), "keep me\n");

  await connect(page);
  await page.locator(".rail").getByRole("button", { name: "Chat", exact: true }).click();
  await page.getByTestId("new-chat").click();
  await expect(page.getByRole("heading", { name: "New session" })).toBeVisible();
  const box = page.getByLabel("Message");
  await box.fill(
    `Use the terminal tool twice. First run: ls ${scratch} . Then run: rm -rf ${junk} . ` +
      "Write no text between the two commands. After that, answer in one short sentence. " +
      "Do not use any other tool.",
  );
  await shot(page, "05-chat-new");
  await box.press("Enter");

  // The command that deletes waits for a button.
  const approval = page.getByTestId("approval");
  await expect(approval).toBeVisible({ timeout: 120_000 });
  // two calls are one group: folded, it shows only the call that waits, with its buttons
  const group = page.getByTestId("tool-group");
  await expect(group).toBeVisible();
  await expect(page.getByTestId("tool-row")).toHaveCount(1);
  await expect(page.getByTestId("tool-row").first()).toHaveAttribute("data-status", "waiting");
  await group.click();
  await expect(page.getByTestId("tool-row").first()).toHaveAttribute("data-status", "ok");
  expect(existsSync(junk)).toBe(true);
  await shot(page, "06-chat-approval");

  // The app goes away and comes back: the turn is still waiting, and the app attaches to it.
  await page.reload();
  await expect(page.getByTestId("approval")).toBeVisible({ timeout: 30_000 });
  // approving is a hold: a plain click leaves the approval waiting
  await page.getByTestId("approve").click();
  await page.waitForTimeout(800);
  await expect(page.getByTestId("approval")).toBeVisible();
  await page.getByTestId("approve").click({ delay: 1600 });

  await expect(page.getByTestId("send")).toBeVisible({ timeout: 120_000 });
  await expect(page.getByTestId("tool-group-summary")).toHaveText("Ran 2 commands");
  await page.getByTestId("tool-group").click();
  const rows = page.getByTestId("tool-row");
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(1)).toHaveAttribute("data-status", "ok");
  expect(existsSync(junk)).toBe(false);
  expect(existsSync(join(scratch, "keep.txt"))).toBe(true);
  await expect(page.getByTestId("tools-card")).toContainText("terminal");
  await expect(page.getByTestId("context-card")).not.toContainText("empty");
  await page.waitForTimeout(1500);
  await shot(page, "07-chat-done");

  // Home now lists the session.
  await page.locator(".rail").getByRole("button", { name: "Home", exact: true }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
  await shot(page, "08-home-after");
});
