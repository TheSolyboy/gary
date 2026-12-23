/**
 * The Memory page close in, with made-up memories in the browser-only demo: the wheel goes to what
 * is under the pointer, the nearest memories get their words, words never overlap and open their
 * memory, a phone's sheet never hides the memory it is about, and Motion Reduced stands still. The
 * iPhone's bundled page runs the same engine, so its bridge is tried here too.
 *
 *   npm run build:demo && npm run e2e:memory
 */

import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const TOPICS = ["The bike", "The garden", "The backup", "The oven", "The trip", "The website"];
/** Six topics of twenty memories: one well-linked memory each, the rest linked to it and a few others. */
function graph(per = 20) {
  const nodes: unknown[] = [];
  const edges: [number, number, number, number][] = [];
  const now = Math.floor(Date.now() / 1000);
  TOPICS.forEach((topic, t) => {
    const first = t * per;
    for (let i = 0; i < per; i++) {
      const kind = ["experience", "world", "observation"][i % 3];
      nodes.push([`m${first + i}`, kind, now - (first + i) * 90_000, `${topic} needs a look at part ${i} before the weekend`, 0, 0, i ? 3 : per, 0]);
      if (i) edges.push([first, first + i, 1, 4]);
      if (i > 2) edges.push([first + i - 2, first + i, 0.6, 1]);
    }
    if (t) edges.push([first - per, first, 0.5, 2]);
  });
  return {
    bank: "gary",
    total: nodes.length,
    shape: "compact",
    fields: ["id", "fact_type", "saved", "text", "semantic", "temporal", "entity", "causal"],
    nodes,
    edges,
  };
}

async function open(page: Page, motion: "full" | "reduced", view: "3d" | "flat" = "3d") {
  await page.route("**/demo-data.json", async (route) => {
    const data = await (await route.fetch()).json();
    data.fixtures["GET /v1/memory/graph?limit=all&shape=compact"].text = JSON.stringify(graph());
    await route.fulfill({ json: data });
  });
  await page.addInitScript(
    ([motion, view]) => {
      localStorage.setItem("gary.motion", motion);
      localStorage.setItem("gary.memoryView", view);
    },
    [motion, view],
  );
  await page.goto("/");
  await page.waitForFunction(() => document.querySelector(".rail, .tabbar")?.textContent);
  await page.addStyleTag({ content: ".demo-banner{display:none!important}" });
  await page.evaluate(() => (window.location.hash = "#/memory"));
  await expect(page.getByTestId("constellation").locator("canvas")).toBeVisible();
  await page.waitForTimeout(2500);
}

const call = <T>(page: Page, name: string) =>
  page.getByTestId("constellation").evaluate((el, fn) => (el as unknown as Record<string, () => unknown>)[fn](), name) as Promise<T>;
const points = (page: Page) => call<{ x: number; y: number; links: number }[]>(page, "garyPoints");
const boxOf = async (page: Page) => (await page.getByTestId("constellation").boundingBox())!;

/** The words on the picture now, where they are. */
const words = (page: Page) =>
  page.locator(".mlab").evaluateAll((all) =>
    all
      .filter((el) => Number(getComputedStyle(el).opacity) > 0.3)
      .map((el) => ({ text: el.textContent ?? "", rect: el.getBoundingClientRect().toJSON() as DOMRect, cut: el.scrollHeight > el.clientHeight + 1 })),
  );

async function wheelAt(page: Page, x: number, y: number, notches: number, dy = -100) {
  await page.mouse.move(x, y);
  for (let i = 0; i < notches; i++) {
    await page.mouse.wheel(0, dy);
    await page.waitForTimeout(60);
  }
  await page.waitForTimeout(900);
}

test("the wheel goes to the memory under the pointer, and out again to the whole cloud", async ({ page }) => {
  await open(page, "reduced");
  const box = await boxOf(page);
  const before = await points(page);
  // a well-linked memory away from the middle
  const index = before
    .map((p, i) => ({ ...p, i }))
    .filter((p) => p.links >= 20 && p.x > 220 && p.x < box.width - 60 && p.y > 60 && p.y < box.height - 60)
    .sort((a, b) => Math.hypot(b.x - box.width / 2, b.y - box.height / 2) - Math.hypot(a.x - box.width / 2, a.y - box.height / 2))[0].i;
  const at = before[index];
  const far = await call<number>(page, "garyDistance");
  await wheelAt(page, box.x + at.x, box.y + at.y, 9);
  const near = await call<number>(page, "garyDistance");
  expect(near).toBeLessThan(far * 0.35);
  const now = (await points(page))[index];
  expect(Math.hypot(now.x - at.x, now.y - at.y)).toBeLessThan(14);
  await wheelAt(page, box.x + at.x, box.y + at.y, 16, 100);
  const home = await points(page);
  const middle = (list: { x: number; y: number }[]) => [
    list.reduce((s, p) => s + p.x, 0) / list.length,
    list.reduce((s, p) => s + p.y, 0) / list.length,
  ];
  const [mx, my] = middle(home);
  expect(Math.abs(mx - box.width / 2)).toBeLessThan(box.width * 0.12);
  expect(Math.abs(my - box.height / 2)).toBeLessThan(box.height * 0.14);
});

test("a turn of the wheel is spent over several frames, not in one jump", async ({ page }) => {
  await open(page, "full");
  const box = await boxOf(page);
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  const seen = await page.getByTestId("constellation").evaluate(async (el) => {
    const read = () => (el as unknown as { garyDistance: () => number }).garyDistance();
    const out = [read()];
    el.querySelector("canvas")!.dispatchEvent(
      new WheelEvent("wheel", { deltaY: -100, clientX: innerWidth / 2, clientY: innerHeight / 2, bubbles: true, cancelable: true }),
    );
    // counted in frames, not seconds: without a GPU on a busy machine a second may be one frame
    const until = performance.now() + 30_000;
    let still = 0;
    while (still < 4 && performance.now() < until) {
      await new Promise((r) => requestAnimationFrame(r));
      const now = read();
      still = out.length > 1 && now !== out[0] && Math.abs(now - out[out.length - 1]) < 1e-5 ? still + 1 : 0;
      out.push(now);
    }
    return out;
  });
  const total = seen[0] - seen[seen.length - 1];
  expect(total).toBeGreaterThan(0.1);
  const steps = seen.slice(1).map((d, i) => seen[i] - d);
  expect(Math.max(...steps)).toBeLessThan(total * 0.8);
  for (const step of steps) expect(step).toBeGreaterThan(-1e-6);
});

for (const view of ["3d", "flat"] as const) {
  test(`close in, words stand beside the memories, apart and whole (${view})`, async ({ page }) => {
    await open(page, "reduced", view);
    const box = await boxOf(page);
    expect((await words(page)).length).toBeLessThanOrEqual(16);
    const hub = (await points(page)).find((p) => p.links >= 20)!;
    await wheelAt(page, box.x + hub.x, box.y + hub.y, view === "3d" ? 9 : 8);
    await page.mouse.move(box.x + box.width / 2, box.y - 6);
    await page.waitForTimeout(700);
    const shown = await words(page);
    expect(shown.length).toBeGreaterThan(2);
    shown.forEach((a, i) => {
      expect(a.cut, a.text).toBe(false);
      expect(a.rect.left).toBeGreaterThanOrEqual(box.x);
      expect(a.rect.right).toBeLessThanOrEqual(box.x + box.width);
      for (const b of shown.slice(i + 1)) {
        const apart = a.rect.right <= b.rect.left || b.rect.right <= a.rect.left || a.rect.bottom <= b.rect.top || b.rect.bottom <= a.rect.top;
        expect(apart, `${a.text} / ${b.text}`).toBe(true);
      }
    });
    // a click on the words opens that memory
    const pick = shown[0];
    await page.mouse.click(pick.rect.left + pick.rect.width / 2, pick.rect.top + pick.rect.height / 2);
    await expect(page.getByTestId("memory-text")).toContainText(pick.text.replace(/…$/, "").trim());
    await page.getByTestId("constellation").focus();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("memory-detail")).toHaveCount(0);
  });
}

test("a drag that starts on words turns the picture and opens nothing; Reduced stands still", async ({ page }) => {
  await open(page, "reduced");
  const box = await boxOf(page);
  const hub = (await points(page)).find((p) => p.links >= 20)!;
  await wheelAt(page, box.x + hub.x, box.y + hub.y, 8);
  const label = (await words(page))[0].rect;
  const a = await points(page);
  await page.mouse.move(label.left + 8, label.top + 6);
  await page.mouse.down();
  await page.mouse.move(label.left + 150, label.top + 30, { steps: 6 });
  await page.mouse.up();
  await page.waitForTimeout(1500);
  const b = await points(page);
  expect(a.some((p, i) => Math.hypot(b[i].x - p.x, b[i].y - p.y) > 25)).toBe(true);
  await expect(page.getByTestId("memory-detail")).toHaveCount(0);
  await expect.poll(() => call<boolean>(page, "garyRunning"), { timeout: 8000 }).toBe(false);
  const c = await points(page);
  await page.waitForTimeout(500);
  const d = await points(page);
  expect(Math.max(...c.map((p, i) => Math.hypot(d[i].x - p.x, d[i].y - p.y)))).toBeLessThan(0.5);
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  test("the open memory is in the part of the picture its sheet leaves", async ({ page }) => {
    await open(page, "reduced");
    const box = await boxOf(page);
    const hub = (await points(page)).map((p, i) => ({ ...p, i })).find((p) => p.links >= 20)!;
    await page.touchscreen.tap(box.x + hub.x, box.y + hub.y);
    await expect(page.getByTestId("memory-detail")).toBeVisible();
    await page.waitForTimeout(1500);
    const index = await call<number>(page, "garySelected");
    expect(index).toBeGreaterThanOrEqual(0);
    const at = (await points(page))[index];
    const sheet = (await page.locator(".mside").boundingBox())!;
    expect(box.y + at.y).toBeLessThan(sheet.y - 20);
    expect(at.y).toBeGreaterThan(20);
    expect(Math.abs(at.x - box.width / 2)).toBeLessThan(30);
  });

  test("the iPhone's page: data in, a tap out, and the memory clear of the sheet", async ({ page }) => {
    const html = readFileSync(join(import.meta.dirname, "../../ios/Gary/Resources/memory-stage.html"), "utf8");
    await page.addInitScript(() => {
      const sent: unknown[] = [];
      Object.assign(window, { sent, webkit: { messageHandlers: { gary: { postMessage: (m: unknown) => sent.push(m) } } } });
    });
    await page.route("**/stage.html", (route) => route.fulfill({ contentType: "text/html", body: html }));
    await page.route("**/*.ttf", (route) => route.fulfill({ status: 404 }));
    await page.goto("/stage.html");
    type Bridge = { sent: { type: string; id?: string | null }[]; gary: Record<string, (value?: unknown) => { nodes: number; failed: boolean }> };
    const info = await page.evaluate((data) => {
      const w = window as unknown as Bridge;
      w.gary.setMotion(false);
      w.gary.setGraph(data);
      return w.gary.info();
    }, graph());
    expect(info).toMatchObject({ nodes: 120, failed: false });
    await page.waitForTimeout(1500);
    await page.evaluate(() => (window as unknown as Bridge).gary.setSelected("m0"));
    await page.waitForTimeout(1500);
    // the open memory's neighbours have their words in what the bar above and the sheet below
    // leave of the picture; a tap on them says which memory was meant
    const shown = await words(page);
    expect(shown.length).toBeGreaterThan(0);
    for (const { rect } of shown) {
      expect(rect.top).toBeGreaterThan(100);
      expect(rect.bottom).toBeLessThan(844 * 0.52);
    }
    await page.touchscreen.tap(shown[0].rect.left + shown[0].rect.width / 2, shown[0].rect.top + shown[0].rect.height / 2);
    const sent = await page.evaluate(() => (window as unknown as Bridge).sent);
    expect(sent[0].type).toBe("ready");
    expect(sent.at(-1)!.type).toBe("select");
    expect(sent.at(-1)!.id).toMatch(/^m\d+$/);
    await page.evaluate(() => (window as unknown as Bridge).gary.setMatched(["m21", "m22"]));
    await page.evaluate(() => (window as unknown as Bridge).gary.home());
  });
});
