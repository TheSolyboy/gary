import { describe, expect, it } from "vitest";
import { IMAGE_MAX_PIXELS, PACKAGE_MAX_PIXELS, dataPictureBytes, pictureFacts, pictureProblem } from "./pictures";
import { dataUrl, jpeg, png, webp } from "./pictures.fixtures";

describe("a theme's pictures, read from their bytes (schema.py image_facts)", () => {
  it("reads the size of a still PNG, JPEG and WebP", () => {
    expect(pictureFacts(png(1920, 1200))).toEqual({ kind: "png", width: 1920, height: 1200, animated: false });
    expect(pictureFacts(jpeg(640, 480))).toEqual({ kind: "jpeg", width: 640, height: 480, animated: false });
    expect(pictureFacts(webp(1920, 1200))).toEqual({ kind: "webp", width: 1920, height: 1200, animated: false });
    expect(pictureFacts(webp(300, 200, "still-x"))).toEqual({ kind: "webp", width: 300, height: 200, animated: false });
  });

  it("finds an animation in every format a package may hold", () => {
    for (const chunk of ["acTL", "fcTL", "fdAT"] as const) expect(pictureFacts(png(240, 80, chunk))?.animated, chunk).toBe(true);
    for (const how of ["flag", "anim", "anmf"] as const) expect(pictureFacts(webp(240, 80, how))?.animated, how).toBe(true);
    expect(pictureProblem(pictureFacts(png(240, 80, "acTL")))).toMatch(/animated/);
  });

  it("refuses bytes whose chunks do not add up, and what is not a picture", () => {
    const cut = png(10, 10).slice(0, 30);
    expect(pictureFacts(cut)).toBeNull();
    expect(pictureFacts(new TextEncoder().encode("<svg/>"))).toBeNull();
    expect(pictureProblem(null)).toMatch(/cannot be read/);
  });

  it("refuses a picture too big on its own", () => {
    expect(pictureProblem(pictureFacts(png(8193, 10)))).toMatch(/too big/);
    expect(pictureProblem(pictureFacts(png(8192, 4395)))).toMatch(/too big/);
    expect(8192 * 4394).toBeLessThanOrEqual(IMAGE_MAX_PIXELS);
    expect(pictureProblem(pictureFacts(png(8192, 4394)))).toBeNull();
    expect(PACKAGE_MAX_PIXELS).toBe(36_000_000);
  });

  it("reads a data: picture's bytes", () => {
    expect(pictureFacts(dataPictureBytes(dataUrl("image/png", png(2, 3)))!)).toMatchObject({ width: 2, height: 3 });
    expect(dataPictureBytes("data:image/svg+xml;base64,AAAA")).toBeNull();
  });
});
