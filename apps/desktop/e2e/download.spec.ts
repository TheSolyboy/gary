/**
 * The download button (components/DownloadButton.tsx) in the web UI against a real daemon and a
 * fake model, with a proxy of the spec's own in between that can slow a file down, cut it off or
 * refuse it: the ring fills as the file comes, a check only when it is saved, a press cancels, a
 * failure says why and the same button tries again, and a 200 MB file is not read into the page.
 *
 *   python -m tests.fake_compaction_model --port 7772
 *   GARY_HOME=<throwaway> gary serve --port 7771      # config as for e2e/compaction.spec.ts
 *   GARY_E2E_GARY_HOME=<that home> npm run e2e:download
 *
 *   GARY_E2E_SHOTS   where the pictures and the recording go
 */

import { expect, test, type Page } from "@playwright/test";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync, copyFileSync } from "node:fs";
import { createServer, request, type Server } from "node:http";
import { join } from "node:path";
import { crc32, deflateSync } from "node:zlib";

const GARY = new globalThis.URL(process.env.GARY_E2E_GARY_URL ?? "http://127.0.0.1:7771");
const MODEL = (process.env.GARY_E2E_GARY_MODEL ?? "http://127.0.0.1:7772").replace(/\/$/, "");
const HOME = process.env.GARY_E2E_GARY_HOME;
const TOKEN = HOME && existsSync(join(HOME, "serve.token")) ? readFileSync(join(HOME, "serve.token"), "utf8").trim() : "";
const SHOTS = process.env.GARY_E2E_SHOTS ?? join(import.meta.dirname, "shots", "download");
const PROXY = 7799;
const URL = `http://127.0.0.1:${PROXY}`;

test.skip(!TOKEN, "set GARY_E2E_GARY_HOME to a throwaway Gary home and run the fake model");
test.describe.configure({ mode: "serial" });

/** What the proxy does to a file on its way. */
const rule = { rate: 0, cut: false, refuse: false, unsized: false, asked: 0, closed: 0 };
let proxy: Server;
let chat = "";

const files = { small: ["Quarterly report.zip", 9_400_000], big: ["Backup of the house.tar", 200_000_000] } as const;
const DOT = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");
/** 480 x 300, drawn here: sky over grass. */
function picture(): Buffer {
  const [w, h] = [480, 300];
  const rows = Buffer.alloc(h * (1 + w * 3));
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) rows.set(y < 180 ? [110, 150, 190] : [70, 120, 60], y * (1 + w * 3) + 1 + x * 3);
  const chunk = (type: string, data: Buffer) => {
    const body = Buffer.concat([Buffer.from(type), data]);
    const out = Buffer.alloc(body.length + 8);
    out.writeUInt32BE(data.length, 0);
    body.copy(out, 4);
    out.writeUInt32BE(crc32(body), body.length + 4);
    return out;
  };
  const head = Buffer.alloc(13);
  head.writeUInt32BE(w, 0);
  head.writeUInt32BE(h, 4);
  head.set([8, 2, 0, 0, 0], 8);
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", head), chunk("IDAT", deflateSync(rows)), chunk("IEND", Buffer.alloc(0))]);
}

test.beforeAll(async () => {
  mkdirSync(SHOTS, { recursive: true });
  proxy = createServer((req, res) => {
    const file = req.url!.includes("/attachments/");
    if (file && rule.refuse) {
      res.writeHead(500, { "content-type": "application/json" });
      return res.end(JSON.stringify({ error: "The disk with the file is not there." }));
    }
    const out = request({ host: GARY.hostname, port: GARY.port, path: req.url, method: req.method, headers: req.headers }, (answer) => {
      if (rule.unsized && req.url!.includes("messages=1")) {
        // a file whose size nobody says
        const parts: Buffer[] = [];
        answer.on("data", (d) => parts.push(d));
        answer.on("end", () => {
          const body = Buffer.from(Buffer.concat(parts).toString().replace(/"size":\s*\d+/g, '"size":0'));
          res.writeHead(answer.statusCode!, { ...answer.headers, "content-length": String(body.length) });
          res.end(body);
        });
        return;
      }
      if (file && !String(answer.headers["content-type"]).startsWith("image/")) rule.asked++; // not the thumbnail
      const headers = { ...answer.headers };
      if (file && rule.unsized) delete headers["content-length"];
      res.writeHead(answer.statusCode!, headers);
      if (!file || !rule.rate) return void answer.pipe(res);
      const size = Number(answer.headers["content-length"]);
      let sent = 0;
      res.on("close", () => {
        if (sent < size) rule.closed++;
        answer.destroy();
      });
      answer.on("data", (d: Buffer) => {
        sent += d.length;
        if (rule.cut && sent > size / 2) return void res.destroy();
        res.write(d);
        answer.pause();
        setTimeout(() => answer.resume(), (d.length / rule.rate) * 1000);
      });
      answer.on("end", () => res.end());
    });
    req.pipe(out);
  });
  await new Promise<void>((done) => proxy.listen(PROXY, "127.0.0.1", done));

  const headers = { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" };
  const at = (path: string, body: unknown) => fetch(new globalThis.URL(path, GARY), { method: "POST", headers, body: JSON.stringify(body) });
  const calls = [];
  for (const [name, size] of Object.values(files)) {
    writeFileSync(join(HOME!, name), Buffer.alloc(size, 7));
    calls.push({ name: "send_file", arguments: { path: join(HOME!, name) } });
  }
  // a picture of one pixel and one of an ordinary size
  for (const [name, data] of [["dot.png", DOT], ["Garden.png", picture()]] as const) {
    writeFileSync(join(HOME!, name), data);
    calls.push({ name: "send_file", arguments: { path: join(HOME!, name) } });
  }
  await fetch(`${MODEL}/_fake`, { method: "POST", body: JSON.stringify({ rules: [{ when: "Send me the files", calls, says: "Here they are." }], hold: false, turn_hold: false }) });
  chat = ((await (await at("/v1/sessions", {})).json()) as { id: string }).id;
  await (await at(`/v1/sessions/${chat}/turns`, { text: "Send me the files" })).text();
});
test.afterAll(() => {
  proxy?.closeAllConnections();
  proxy?.close();
});
test.beforeEach(() => Object.assign(rule, { rate: 0, cut: false, refuse: false, unsized: false, asked: 0, closed: 0 }));

async function open(page: Page) {
  await page.goto(URL + "/");
  await page.fill("#token", TOKEN);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByTestId("sessions-table")).toBeVisible();
  await page.evaluate((id) => (location.hash = "#/chat/" + id), chat);
  await expect(page.getByTestId("attachment").first()).toBeVisible();
}
const card = (page: Page, name: string) => page.getByTestId("attachment").filter({ hasText: name });
const button = (page: Page, name: string) => card(page, name).getByTestId("save-image");
const drawn = async (page: Page, name: string) =>
  Number((await card(page, name).getByTestId("download-ring").getAttribute("stroke-dasharray"))!.split(" ")[0]);
const shot = async (page: Page, name: string) => {
  await page.mouse.move(5, 400);
  await page.waitForTimeout(150);
  await page.screenshot({ path: join(SHOTS, `${test.info().project.name}-${name}.png`) });
};

test("the ring fills as the file comes, and the check is for a saved file", async ({ page }) => {
  await open(page);
  const [name, size] = files.small;
  await shot(page, "1-idle");
  rule.rate = 2_000_000;
  const saved = page.waitForEvent("download");
  await button(page, name).click();
  await expect(card(page, name).getByTestId("download-ring")).toBeVisible({ timeout: 500 });
  await expect.poll(() => drawn(page, name)).toBeGreaterThan(20);
  const early = await drawn(page, name);
  await expect(button(page, name)).not.toHaveClass(/\bdone\b/);
  await shot(page, "2-loading");
  await expect.poll(() => drawn(page, name)).toBeGreaterThan(early + 20);
  const file = await (await saved).path();
  expect(createHash("sha256").update(readFileSync(file)).digest("hex")).toBe(createHash("sha256").update(Buffer.alloc(size, 7)).digest("hex"));
  await expect(button(page, name)).toHaveClass(/\bdone\b/);
  await shot(page, "3-done");
  await expect(button(page, name)).not.toHaveClass(/\bdone\b/);
  expect(rule.asked).toBe(1);
});

test("a picture's button is inside it, however small the picture", async ({ page }) => {
  await open(page);
  const column = (await page.getByTestId("message-attachments").first().boundingBox())!;
  const pictures = page.locator(".att-pic");
  await expect(pictures).toHaveCount(2);
  for (const pic of await pictures.all()) {
    const box = (await pic.boundingBox())!;
    const at = (await pic.getByTestId("save-image").boundingBox())!;
    expect(at.x).toBeGreaterThanOrEqual(Math.max(box.x, column.x));
    expect(at.y).toBeGreaterThanOrEqual(box.y);
    expect(at.x + at.width).toBeLessThanOrEqual(box.x + box.width);
    expect(at.y + at.height).toBeLessThanOrEqual(box.y + box.height);
  }
  await pictures.last().scrollIntoViewIfNeeded();
  await shot(page, "6-pictures");
  const pic = pictures.last();
  const ring = async () => [(await pic.getByTestId("save-image").boundingBox())!, (await pic.locator(".dl-ring").boundingBox())!];
  rule.refuse = true;
  await pic.getByTestId("save-image").click();
  await expect(pic.getByTestId("download-error")).toBeVisible();
  await shot(page, "7-picture-error");
  rule.refuse = false;
  // held where it is, so the ring can be measured
  await page.route("**/attachments/**", () => {});
  await pic.getByTestId("save-image").click();
  await expect(pic.locator(".dl-ring")).toBeVisible();
  const [button_, around] = await ring();
  expect(Math.abs(button_.x - around.x)).toBeLessThan(2);
  expect(Math.abs(button_.y - around.y)).toBeLessThan(2);
});

test("a press cancels, and a double click does not", async ({ page }) => {
  await open(page);
  const [name] = files.small;
  let downloads = 0;
  page.on("download", () => downloads++);
  rule.rate = 1_000_000;
  await button(page, name).dblclick();
  await expect.poll(() => drawn(page, name)).toBeGreaterThan(10);
  await expect(button(page, name)).toHaveAttribute("aria-label", /^Cancel download of/);
  await button(page, name).click();
  await expect(card(page, name).getByTestId("download-ring")).toHaveCount(0);
  await expect(button(page, name)).toHaveAttribute("aria-label", `Download ${name}`);
  await expect.poll(() => rule.closed).toBe(1);
  expect([rule.asked, downloads]).toEqual([1, 0]);
});

test("a failure says why, and the same button tries again", async ({ page }) => {
  await open(page);
  const [name] = files.small;
  rule.refuse = true;
  await button(page, name).click();
  await expect(card(page, name).getByTestId("download-error")).toContainText("The disk with the file is not there.");
  await shot(page, "4-error");
  Object.assign(rule, { refuse: false, cut: true, rate: 20_000_000 });
  await button(page, name).click();
  await expect(card(page, name).getByTestId("download-error")).toContainText("broke off");
  rule.cut = false;
  const saved = page.waitForEvent("download");
  await button(page, name).click();
  await saved;
  await expect(card(page, name).getByTestId("download-error")).toHaveCount(0);
});

test("with no size known a piece of the ring turns", async ({ page }) => {
  Object.assign(rule, { unsized: true, rate: 400_000 });
  await open(page);
  const [name] = files.small;
  await button(page, name).click();
  await expect(card(page, name).locator(".dl-ring.turning")).toBeVisible();
  await page.waitForTimeout(800);
  expect(await drawn(page, name)).toBe(25);
  await shot(page, "5-unknown-size");
  // the app's own Motion setting, as CSS reads it
  await page.evaluate(() => (document.documentElement.dataset.motion = "reduced"));
  await expect.poll(() => card(page, name).locator(".dl-ring").evaluate((e) => getComputedStyle(e).animationName)).toBe("none");
  await button(page, name).click();
});

test("200 MB goes straight to the chosen file, a piece at a time", async ({ page }) => {
  await page.addInitScript(() => {
    const seen = ((window as any).seen = { bytes: 0, largest: 0, closed: false, aborted: false, cancel: false });
    (window as any).showSaveFilePicker = async () => {
      if (seen.cancel) throw new DOMException("closed", "AbortError");
      return {
        createWritable: async () => ({
          write: async (d: Uint8Array) => {
            seen.bytes += d.length;
            seen.largest = Math.max(seen.largest, d.length);
            await new Promise((r) => setTimeout(r, 5));
          },
          close: async () => void (seen.closed = true),
          abort: async () => void (seen.aborted = true),
        }),
      };
    };
  });
  await open(page);
  const [name, size] = files.big;
  // the window closed: nothing is asked of Gary
  await page.evaluate(() => ((window as any).seen.cancel = true));
  await button(page, name).click();
  await expect(button(page, name)).toHaveAttribute("aria-label", `Download ${name}`);
  expect(rule.asked).toBe(0);
  await page.evaluate(() => ((window as any).seen.cancel = false));
  await button(page, name).click();
  await expect(button(page, name)).toHaveClass(/\bloading\b/);
  await expect(button(page, name)).not.toHaveClass(/\bloading\b/, { timeout: 90_000 });
  await expect(button(page, name)).toHaveClass(/\bdone\b/);
  const seen = await page.evaluate(() => (window as any).seen);
  expect(seen).toMatchObject({ bytes: size, closed: true, aborted: false });
  expect(seen.largest).toBeLessThan(5_000_000);
});

test("200 MB where the browser cannot write it is left to the browser's own download", async ({ page }) => {
  await page.addInitScript(() => delete (window as any).showSaveFilePicker);
  await open(page);
  const [name] = files.big;
  const saved = page.waitForEvent("download");
  await button(page, name).click();
  await expect(button(page, name)).toHaveAttribute("aria-label", `The browser is downloading ${name}`);
  await expect(button(page, name)).not.toHaveClass(/\bdone\b/);
  await (await saved).cancel();
  await expect(button(page, name)).toHaveAttribute("aria-label", `Download ${name}`);
});

test("a recording of the ring", async ({ browser }, info) => {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, colorScheme: "dark", recordVideo: { dir: join(SHOTS, "raw"), size: { width: 1280, height: 800 } } });
  const page = await context.newPage();
  await open(page);
  rule.rate = 2_000_000;
  const saved = page.waitForEvent("download");
  await button(page, files.small[0]).click();
  await saved;
  await page.waitForTimeout(2500);
  const video = page.video()!;
  await context.close();
  copyFileSync(await video.path(), join(SHOTS, `${info.project.name}-ring.webm`));
  rmSync(join(SHOTS, "raw"), { recursive: true, force: true });
});

/** Where the button stands in a file card: its middle against the name's, its distance from the
 * size and from the card's edge. */
const place = (page: Page, name: string) =>
  card(page, name).evaluate((el) => {
    const box = (q: string) => el.querySelector(q)!.getBoundingClientRect();
    const [button, size, title, card_] = [box('[data-testid="save-image"]'), box(".att-card-row em"), box(".att-card-row .att-n"), el.getBoundingClientRect()];
    const one = (n: number) => Math.round(n * 2) / 2;
    return {
      offLine: one(button.top + button.height / 2 - (title.top + title.height / 2)),
      fromSize: one(button.left - size.right),
      fromEdge: one(card_.right - button.right),
      size: [button.width, button.height],
    };
  });
/** The same as before the button could show anything (main at 3caca24, measured). */
const PLACE = { offLine: 0, fromSize: 8, fromEdge: 8, size: [30, 30] };

test("the button keeps its place in the file card, whatever it shows", async ({ page }) => {
  await open(page);
  const [name] = files.small;
  const now = () => place(page, name);
  expect(await now()).toEqual(PLACE);
  rule.rate = 1_500_000;
  await button(page, name).click();
  await expect(card(page, name).getByTestId("download-ring")).toBeVisible();
  expect(await now()).toEqual(PLACE);
  await expect(button(page, name)).toHaveClass(/\bdone\b/, { timeout: 30_000 });
  expect(await now()).toEqual(PLACE);
  rule.refuse = true;
  await expect(button(page, name)).not.toHaveClass(/\bdone\b/);
  await button(page, name).click();
  await expect(card(page, name).getByTestId("download-error")).toBeVisible();
  expect(await now()).toEqual(PLACE);
});
