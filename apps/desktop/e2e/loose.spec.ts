/**
 * Small faults of the layout that only show in a narrow window (390 px, a phone's browser) or
 * with long names: the slash menu is as wide as the message box and no wider, a model menu with
 * a long model name keeps inside the window and cuts no line off, and Home's agent tile has no
 * dash where a model's name would be. Each is checked at 390 and at 1440 px.
 *
 *   GARY_E2E_URL / GARY_E2E_HOME   a throwaway daemon (nothing is written)
 *   GARY_E2E_APP                   the built app on vite preview
 *   GARY_E2E_SHOTS                 where the pictures go
 */

import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const URL = process.env.GARY_E2E_URL ?? "http://127.0.0.1:7517";
const HOME = process.env.GARY_E2E_HOME;
const TOKEN = HOME ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const SHOTS = join(process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots"), "loose");

test.skip(!TOKEN || !HOME, "set GARY_E2E_HOME to a throwaway Gary home");
mkdirSync(SHOTS, { recursive: true });

const LONG = "anthropic/claude-sonnet-5.5-extended-thinking-preview-20261201";
const MODELS = {
  providers: [
    { name: "claude", access: "subscription", models: ["claude-fable-5-2", "claude-haiku-5-5"] },
    { name: "openrouter", access: "key", models: [LONG, "meta-llama/llama-4-maverick-17b-128e-instruct-fp8"] },
  ],
  efforts: ["low", "medium", "high"],
  default_effort: "medium",
};

/** The app signed in, motion still, with models whose names are long. */
async function open(page: Page, path: string) {
  await page.addInitScript(
    ([url, token]) => {
      localStorage.setItem("gary.motion", "reduced");
      localStorage.setItem("gary.url", url);
      sessionStorage.setItem("gary.token", token);
    },
    [URL, TOKEN],
  );
  await page.route((u) => u.href.startsWith(URL) && u.pathname === "/v1/models", (route) => route.fulfill({ json: MODELS }));
  await page.goto(path);
}

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

for (const [width, height] of [
  [390, 844],
  [1440, 900],
]) {
  test.describe(`${width} px wide`, () => {
    test.use({ viewport: { width, height } });

    test("the slash menu is as wide as the message box, on Home and in a chat", async ({ page }) => {
      for (const [where, path] of [
        ["home", "/#/"],
        ["chat", "/#/chat"],
      ]) {
        await open(page, path);
        const input = page.locator(".minput").first();
        await expect(input).toBeVisible();
        await input.locator("textarea, [contenteditable]").first().click();
        await page.keyboard.type("/");
        const menu = page.getByTestId("slash-menu");
        await expect(menu).toBeVisible();
        const [m, box] = await Promise.all([menu.boundingBox(), input.boundingBox()]);
        expect(m && box, "both are drawn").toBeTruthy();
        expect(Math.round(m!.x), `${where}: its left edge is the box's`).toBeGreaterThanOrEqual(Math.round(box!.x) - 1);
        expect(Math.round(m!.x + m!.width), `${where}: its right edge is the box's`).toBeLessThanOrEqual(Math.round(box!.x + box!.width) + 1);
        expect(m!.x + m!.width, `${where}: inside the window`).toBeLessThanOrEqual(width);
        await page.screenshot({ path: join(SHOTS, `slash-${where}-${width}.png`) });
        await page.keyboard.press("Backspace");
      }
    });

    test("a model menu with a long name keeps inside the window and cuts no line off", async ({ page }) => {
      await open(page, "/#/chat");
      const picker = page.getByTestId("model-picker").first();
      await expect(picker).toBeVisible();
      await picker.click();
      const menu = page.locator(".pop.floating");
      await expect(menu).toContainText("llama-4-maverick");
      await page.waitForTimeout(200);
      const seen = await menu.evaluate((el) => {
        const r = el.getBoundingClientRect();
        const rows = [...el.querySelectorAll("button")].map((b) => {
          const q = b.getBoundingClientRect();
          return { left: q.left, right: q.right, cut: b.scrollWidth > b.clientWidth + 1 };
        });
        return { left: r.left, right: r.right, sideways: el.scrollWidth > el.clientWidth + 1, rows, window: innerWidth };
      });
      expect(seen.left, "a margin on the left").toBeGreaterThanOrEqual(8);
      expect(seen.right, "a margin on the right").toBeLessThanOrEqual(seen.window - 8);
      expect(seen.sideways, "nothing to scroll sideways").toBe(false);
      for (const row of seen.rows) {
        expect(row.cut, "no line is cut off").toBe(false);
        expect(row.right).toBeLessThanOrEqual(seen.right);
      }
      await page.screenshot({ path: join(SHOTS, `model-menu-${width}.png`) });
    });

    test("Home's agent tile has no dash where a model's name would be", async ({ page }) => {
      // an agent whose model Gary does not name (it runs on the default one)
      await page.route(
        (u) => u.href.startsWith(URL) && u.pathname === "/v1/agents",
        (route) => route.fulfill({ json: { agents: [{ id: "gary", name: "Gary", colour: "#f2902b", model: "", state: "idle" }] } }),
      );
      await open(page, "/#/");
      const tile = page.getByTestId("agent-tile").first();
      await expect(tile).toContainText("The default model");
      expect(await tile.innerText()).not.toMatch(/[\u2012-\u2015]/);
      await page.screenshot({ path: join(SHOTS, `home-agents-${width}.png`) });
    });
  });
}
