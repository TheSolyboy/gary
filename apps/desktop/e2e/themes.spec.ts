/**
 * Themes against a real daemon and the fakes of tests/fake_themes.py (a fake GitHub and a fake
 * website, stocked with the website's example themes): install from the marketplace, use,
 * preview and back, a newer commit and Update, remove the active theme, the marketplace off, the
 * website down, an install that fails the checks, and a stored file with a problem. Pictures of
 * each state go to GARY_E2E_SHOTS.
 *
 *   python -m tests.fake_themes --github 7528 --site 7529 --examples <gary-site>/examples
 *   GARY_THEMES_GITHUB_API=http://127.0.0.1:7528/api GARY_THEMES_GITHUB_RAW=http://127.0.0.1:7528/raw \
 *     GARY_HOME=<throwaway> gary serve      # [themes] market = "http://127.0.0.1:7529"
 *   GARY_E2E_URL / GARY_E2E_HOME   that daemon (themes/ in its home may be written)
 *   GARY_E2E_THEMES_SITE           the fake website (default http://127.0.0.1:7529)
 */

import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const SITE = process.env.GARY_E2E_THEMES_SITE ?? "http://127.0.0.1:7529";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots");

test.skip(!TOKEN || !HOME, "set GARY_E2E_HOME to a throwaway Gary home and run the theme fakes");
test.describe.configure({ mode: "serial" });
mkdirSync(SHOTS, { recursive: true });

const ROSE = "gary-themes/rose-quartz";
const TEAL = "gary-themes/teal-night";
const BROKEN = "someone/low-ink";
/** Two packages (a stylesheet; a stylesheet and a picture): examples/folio and examples/blueprint. */
const FOLIO = "gary-themes/folio";
const BLUEPRINT = "gary-themes/blueprint";
/** Words no earlier run asked for: the daemon keeps each answer of the website for 5 minutes. */
const RUN = Date.now().toString(36);

async function api<T>(method: string, path: string, body?: unknown): Promise<{ status: number; data: T }> {
  const response = await fetch(URL + path, {
    method,
    headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await response.text();
  return { status: response.status, data: (text ? JSON.parse(text) : null) as T };
}

async function fake(ask: Record<string, unknown>) {
  const response = await fetch(`${SITE}/_fake`, { method: "POST", body: JSON.stringify(ask) });
  expect(response.ok, "the theme fakes answer on 7528/7529").toBe(true);
}

async function connect(page: Page) {
  await page.addInitScript(() => localStorage.setItem("gary.motion", "reduced"));
  await page.goto("/");
  await page.fill("#url", URL);
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
}

const ground = (page: Page) =>
  page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--bg").trim());
const card = (page: Page, section: "installed" | "market", id: string) =>
  page.getByTestId(`themes-${section}`).locator(`[data-id="${id}"]`);

test.beforeAll(async () => {
  const site = await fetch(`${SITE}/api/themes`).catch(() => null);
  test.skip(!site?.ok, "the theme fakes are not running");
  await api("PUT", "/v1/themes/active", { id: "gary" });
  for (const id of [ROSE, TEAL, BROKEN, FOLIO, BLUEPRINT]) await api("DELETE", `/v1/themes/${encodeURIComponent(id)}`);
});

test.afterAll(async () => {
  await fake({ status: null });
  await api("PATCH", "/v1/config", { themes: { market: SITE } });
  await api("PUT", "/v1/themes/active", { id: "gary" });
  for (const id of [ROSE, TEAL, BROKEN, FOLIO, BLUEPRINT]) await api("DELETE", `/v1/themes/${encodeURIComponent(id)}`);
  if (HOME) rmSync(join(HOME, "themes", "e2e-broken.json"), { force: true });
});

test("install from the marketplace, use it, and the whole app wears it", async ({ page }) => {
  await connect(page);
  await page.getByTestId("rail").getByRole("button", { name: "Themes" }).click();
  await expect(page).toHaveURL(/#\/themes$/);
  const rose = card(page, "market", ROSE);
  await expect(rose).toBeVisible();
  await expect(rose.getByTestId("theme-preview")).toHaveAttribute("data-scheme", "light");
  await rose.getByTestId("theme-install").click();
  await expect(rose.getByTestId("theme-installed")).toBeVisible();
  const installed = card(page, "installed", ROSE);
  await expect(installed).toBeVisible();
  expect((await api<{ themes: { id: string; sha: string }[] }>("GET", "/v1/themes")).data.themes.map((t) => t.id)).toContain(ROSE);

  expect(await ground(page)).toBe("#0d0a08");
  await installed.getByTestId("theme-use").click();
  await expect(installed.getByTestId("theme-active")).toBeVisible();
  const light = await ground(page);
  expect(light).not.toBe("#0d0a08");
  expect(await page.evaluate(() => document.documentElement.style.getPropertyValue("color-scheme"))).toBe("light");
  expect((await api<{ active: string }>("GET", "/v1/themes")).data.active).toBe(ROSE);
  await page.screenshot({ path: join(SHOTS, "themes-used.png") });

  // a reload paints it before anything else (theme-boot.js): the very first frame is light
  await page.route(`${URL}/v1/themes`, async (route) => {
    await new Promise((r) => setTimeout(r, 2500));
    await route.continue();
  });
  await page.reload();
  expect(await ground(page)).toBe(light);
  // ... and the Themes screen shows the cached list at once, while Gary is still being asked
  await expect(card(page, "installed", ROSE)).toBeVisible({ timeout: 1500 });
  await page.screenshot({ path: join(SHOTS, "themes-from-cache.png") });
  await page.unroute(`${URL}/v1/themes`);
});

test("preview and back, preview and keep", async ({ page }) => {
  await connect(page);
  await page.goto("/#/themes");
  // the first test left Rose Quartz active: wait until the app wears it
  await expect(card(page, "installed", ROSE).getByTestId("theme-active")).toBeVisible();
  await expect.poll(() => ground(page)).not.toBe("#0d0a08");
  const before = await ground(page);
  const teal = card(page, "market", TEAL);
  await teal.getByTestId("market-preview").click();
  await expect(page.getByTestId("theme-previewing")).toContainText("Teal Night");
  const previewed = await ground(page);
  expect(previewed).not.toBe(before);
  await page.screenshot({ path: join(SHOTS, "themes-previewing.png") });
  await page.getByTestId("theme-back").click();
  await expect(page.getByTestId("theme-previewing")).toHaveCount(0);
  expect(await ground(page)).toBe(before);

  // leaving the screen ends a preview too
  await teal.getByTestId("market-preview").click();
  await page.goto("/#/");
  await expect(page.getByTestId("sessions-table").first()).toBeVisible();
  expect(await ground(page)).toBe(before);

  // Keep installs it and makes it active
  await page.goto("/#/themes");
  await card(page, "market", TEAL).getByTestId("market-preview").click();
  // Keep wears the theme, so it is checked like an approval: a click the moment the bar
  // appears is refused (it could have appeared under the pointer), one a moment later is taken
  await page.getByTestId("theme-keep").click();
  await expect(page.getByTestId("theme-keep")).toHaveAttribute("data-refused", /just/);
  await page.waitForTimeout(500);
  await page.getByTestId("theme-keep").click();
  await expect(page.getByTestId("theme-previewing")).toHaveCount(0);
  await expect(card(page, "installed", TEAL).getByTestId("theme-active")).toBeVisible();
  expect((await api<{ active: string }>("GET", "/v1/themes")).data.active).toBe(TEAL);
  expect(await ground(page)).toBe(previewed);
});

test("a newer commit shows Update, and Update installs it", async ({ page }) => {
  await connect(page);
  const old = (await api<{ themes: { id: string; sha: string }[] }>("GET", "/v1/themes")).data.themes.find((t) => t.id === ROSE)!;
  await fake({ bump: ROSE });
  await page.goto("/#/themes");
  // a new search: the daemon keeps each answer of the website for five minutes
  // the website's search ignores case, the daemon's memory of it does not: a spelling of its own
  const spelled = [..."rose quartz"].map((c, i) => (parseInt(RUN[i % RUN.length], 36) % 2 ? c.toUpperCase() : c)).join("");
  await page.getByTestId("theme-search").fill(spelled);
  const rose = card(page, "market", ROSE);
  await expect(rose.getByTestId("theme-update")).toBeVisible();
  await rose.getByTestId("theme-update").scrollIntoViewIfNeeded();
  await page.screenshot({ path: join(SHOTS, "themes-update.png") });
  await rose.getByTestId("theme-update").click();
  await expect(rose.getByTestId("theme-installed")).toBeVisible();
  const now = (await api<{ themes: { id: string; sha: string }[] }>("GET", "/v1/themes")).data.themes.find((t) => t.id === ROSE)!;
  expect(now.sha).not.toBe(old.sha);
  await expect(card(page, "installed", ROSE)).toContainText(`commit ${now.sha.slice(0, 7)}`);
});

test("removing the active theme asks in the card, and Gary's own comes back", async ({ page }) => {
  await connect(page);
  await api("PUT", "/v1/themes/active", { id: ROSE });
  await page.goto("/#/themes");
  const rose = card(page, "installed", ROSE);
  await expect(rose.getByTestId("theme-active")).toBeVisible();
  // Gary's own can't be removed
  await expect(card(page, "installed", "gary").getByTestId("theme-remove")).toHaveCount(0);
  await rose.getByTestId("theme-remove").click();
  await expect(rose.getByTestId("theme-remove-ask")).toContainText("Remove \u201cRose Quartz\u201d from Gary?");
  await rose.getByTestId("theme-remove-ask").scrollIntoViewIfNeeded();
  await page.screenshot({ path: join(SHOTS, "themes-remove-ask.png") });
  await rose.getByTestId("theme-remove-yes").click();
  await expect(card(page, "installed", ROSE)).toHaveCount(0);
  await expect(card(page, "installed", "gary").getByTestId("theme-active")).toBeVisible();
  expect(await ground(page)).toBe("#0d0a08");
  expect((await api<{ active: string }>("GET", "/v1/themes")).data.active).toBe("gary");
});

test("the marketplace switched off, the website down, the list from before, nothing found", async ({ page }) => {
  await connect(page);
  await api("PATCH", "/v1/config", { themes: { market: "" } });
  await page.goto("/#/themes");
  await expect(page.getByTestId("market-off")).toBeVisible();
  await expect(page.getByTestId("market-card")).toHaveCount(0);
  await expect(page.getByTestId("themes-installed")).toBeVisible();
  await page.getByTestId("market-off").scrollIntoViewIfNeeded();
  await page.screenshot({ path: join(SHOTS, "themes-market-off.png") });
  await api("PATCH", "/v1/config", { themes: { market: SITE } });

  await fake({ status: 503 });
  await page.reload();
  await page.getByTestId("theme-search").fill(`nothing cached ${RUN}`);
  await expect(page.getByTestId("market-error")).toBeVisible();
  await page.getByTestId("market-error").scrollIntoViewIfNeeded();
  await page.screenshot({ path: join(SHOTS, "themes-website-down.png") });

  // the daemon's answer when it still has an older list: 502 with that list and `stale`
  const old = (await api<{ themes: unknown[] }>("GET", "/v1/themes/market?q=&sort=new")).data;
  await page.route(`${URL}/v1/themes/market?*`, (route) =>
    route.fulfill({ status: 502, json: { error: "The marketplace did not answer.", ...old, stale: true } }),
  );
  await page.getByTestId("theme-search").fill("");
  await page.getByTestId("theme-sort-top").click();
  await expect(page.getByTestId("market-stale")).toBeVisible();
  await expect(page.getByTestId("market-card").first()).toBeVisible();
  await page.getByTestId("market-stale").scrollIntoViewIfNeeded();
  await page.screenshot({ path: join(SHOTS, "themes-stale.png") });
  await page.unroute(`${URL}/v1/themes/market?*`);
  await fake({ status: null });

  await page.getByTestId("theme-search").fill(`no theme is called ${RUN}`);
  await expect(page.getByTestId("market-empty")).toBeVisible();
  await page.getByTestId("market-empty").scrollIntoViewIfNeeded();
  await page.screenshot({ path: join(SHOTS, "themes-no-results.png") });
});

test("an install that fails the checks shows the checker's list; a broken file shows its problem", async ({ page }) => {
  await fake({ broken: BROKEN });
  writeFileSync(join(HOME!, "themes", "e2e-broken.json"), '{"gary_theme": 1, "name": "Half"');
  await connect(page);
  await page.goto("/#/themes");
  await page.getByTestId("theme-search").fill("low ink");
  const low = card(page, "market", BROKEN);
  await low.getByTestId("theme-install").click();
  await expect(low.getByTestId("theme-errors")).toContainText("colors.text");
  const broken = card(page, "installed", "file/e2e-broken");
  await expect(broken.getByTestId("theme-problem")).toBeVisible();
  await expect(broken.getByTestId("theme-use")).toHaveCount(0);
  await expect(broken.getByTestId("theme-preview")).toHaveText("No preview");
  await broken.scrollIntoViewIfNeeded();
  await page.screenshot({ path: join(SHOTS, "themes-problem-file.png") });
  await low.scrollIntoViewIfNeeded();
  await page.screenshot({ path: join(SHOTS, "themes-install-fails.png") });
});

test("Settings shows the worn theme and the marketplace switch; Ctrl K has Themes", async ({ page }) => {
  await connect(page);
  await page.goto("/#/settings/appearance");
  await expect(page.getByTestId("appearance-theme-name")).toHaveText("Gary's own look");
  await page.getByTestId("appearance-themes").click();
  await expect(page).toHaveURL(/#\/themes$/);
  await page.goto("/#/settings/features");
  await expect(page.getByText("Theme marketplace")).toBeVisible();
  await page.keyboard.press("Control+k");
  await page.getByTestId("palette").getByRole("textbox").fill("them");
  await expect(page.getByTestId("palette").locator("button.on")).toContainText("Themes");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#\/themes$/);
});

test("a package: Install starts a preview, Keep wears its stylesheet; Preview of one not installed, then Back, removes it", async ({ page }) => {
  await api("PUT", "/v1/themes/active", { id: "gary" });
  await connect(page);
  await page.goto("/#/themes");
  const folio = card(page, "market", FOLIO);
  await expect(folio.getByTestId("market-restyles")).toBeVisible();
  await folio.getByTestId("theme-install").click();
  // installed, and worn as a preview: the stylesheet and the bar in the protected zone
  await expect(page.getByTestId("theme-previewing")).toContainText("Folio");
  await expect.poll(() => page.evaluate(() => document.documentElement.hasAttribute("data-theme-css"))).toBe(true);
  expect((await api<{ active: string }>("GET", "/v1/themes")).data.active).toBe("gary");
  await page.screenshot({ path: join(SHOTS, "themes-package-preview.png") });
  // Keep is checked like an approval: not in the first moment it is shown
  await page.waitForTimeout(500);
  await page.getByTestId("theme-keep").click();
  await expect(card(page, "installed", FOLIO).getByTestId("theme-active")).toBeVisible();
  expect((await api<{ active: string }>("GET", "/v1/themes")).data.active).toBe(FOLIO);
  await expect(card(page, "installed", FOLIO).getByTestId("theme-restyles")).toBeVisible();
  // the stylesheet is there again at the next start, from what the app kept
  await page.reload();
  await expect.poll(() => page.evaluate(() => document.documentElement.hasAttribute("data-theme-css"))).toBe(true);

  // Blueprint, not installed: Preview installs it to wear it (its picture comes from Gary) ...
  const blueprint = card(page, "market", BLUEPRINT);
  await blueprint.getByTestId("market-preview").click();
  await expect(page.getByTestId("theme-previewing")).toContainText("Blueprint");
  await expect.poll(() => page.evaluate(() => document.documentElement.hasAttribute("data-bgpic"))).toBe(true);
  const picture = await page.evaluate(() => document.documentElement.style.getPropertyValue("--bg-picture"));
  expect(picture).toMatch(/^url\("blob:/);
  await page.screenshot({ path: join(SHOTS, "themes-package-try.png") });
  // ... and Back takes it off and removes it again
  await page.getByTestId("theme-back").click();
  await expect(page.getByTestId("theme-previewing")).toHaveCount(0);
  await expect.poll(async () => (await api<{ themes: { id: string }[] }>("GET", "/v1/themes")).data.themes.map((t) => t.id)).not.toContain(BLUEPRINT);
  expect(await page.evaluate(() => document.documentElement.hasAttribute("data-bgpic"))).toBe(false);
  expect((await api<{ active: string }>("GET", "/v1/themes")).data.active).toBe(FOLIO);
  await api("PUT", "/v1/themes/active", { id: "gary" });
});
