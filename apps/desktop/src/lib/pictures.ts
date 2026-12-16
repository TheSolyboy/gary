/**
 * A theme's pictures as the app checks them before it draws one (gary/themes/schema.py
 * `image_facts` and `check_image`, in TypeScript): what kind of picture the bytes are, how big it
 * decodes, and whether it is animated, read from the file's own headers and chunks. A theme's
 * pictures are still (docs/themes.md): an animated PNG (an `acTL`, `fcTL` or `fdAT` chunk anywhere)
 * or an animated WebP (the VP8X animation flag, or an `ANIM` or `ANMF` chunk) is refused, and so is
 * a file whose chunks do not add up. A JPEG has no frames. And a package costs at most
 * `PACKAGE_MAX_PIXELS` decoded, all its pictures together (the stylesheet's small `data:` ones too).
 *
 * The daemon checks the same on every list and every file read; the app checks again because it
 * may be talking to a Gary from before these rules, and because it keeps the files of the theme
 * worn last (IndexedDB) from before them.
 */

export const IMAGE_MAX_SIDE = 8192;
/** One picture, decoded. */
export const IMAGE_MAX_PIXELS = 36_000_000;
/** Every picture of a package together, decoded (schema.py PACKAGE_MAX_PIXELS). */
export const PACKAGE_MAX_PIXELS = 36_000_000;

export type PictureKind = "png" | "jpeg" | "webp";

export interface PictureFacts {
  kind: PictureKind;
  width: number;
  height: number;
  animated: boolean;
}

const ascii = (b: Uint8Array, at: number, n: number) => String.fromCharCode(...b.subarray(at, at + n));
const be32 = (b: Uint8Array, at: number) => ((b[at] << 24) | (b[at + 1] << 16) | (b[at + 2] << 8) | b[at + 3]) >>> 0;
const le32 = (b: Uint8Array, at: number) => (b[at] | (b[at + 1] << 8) | (b[at + 2] << 16) | (b[at + 3] << 24)) >>> 0;
const le24 = (b: Uint8Array, at: number) => b[at] | (b[at + 1] << 8) | (b[at + 2] << 16);
const le16 = (b: Uint8Array, at: number) => b[at] | (b[at + 1] << 8);

/** `png`, `jpeg` or `webp` by the first bytes (schema.py sniff_image), or null. */
export function sniffPicture(b: Uint8Array): PictureKind | null {
  if (b.length >= 8 && b[0] === 0x89 && ascii(b, 1, 7) === "PNG\r\n\x1a\n") return "png";
  if (b.length >= 3 && b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return "jpeg";
  if (b.length >= 12 && ascii(b, 0, 4) === "RIFF" && ascii(b, 8, 4) === "WEBP") return "webp";
  return null;
}

/** Every chunk of a PNG, in order, to the end: null when one runs past the file or IHDR is not first. */
function png(b: Uint8Array): PictureFacts | null {
  let at = 8;
  let first = true;
  let width = 0;
  let height = 0;
  let animated = false;
  while (at + 8 <= b.length) {
    const length = be32(b, at);
    const type = ascii(b, at + 4, 4);
    const end = at + 12 + length;
    if (end > b.length) return null;
    if (first) {
      if (type !== "IHDR" || length < 8) return null;
      width = be32(b, at + 8);
      height = be32(b, at + 12);
      first = false;
    }
    if (type === "acTL" || type === "fcTL" || type === "fdAT") animated = true;
    at = end;
    if (type === "IEND") break;
  }
  if (first) return null;
  return { kind: "png", width, height, animated };
}

/** The first frame's size of a JPEG, by its segments (schema.py _jpeg_size). */
function jpeg(b: Uint8Array): PictureFacts | null {
  let i = 2;
  const n = b.length;
  while (i + 4 <= n) {
    if (b[i] !== 0xff) return null;
    while (i < n && b[i] === 0xff) i++;
    const marker = b[i];
    i++;
    if (marker === 0xd9 || marker === 0xda) return null;
    if (marker === 0x01 || (marker >= 0xd0 && marker <= 0xd8)) continue;
    if (i + 2 > n) return null;
    const length = (b[i] << 8) | b[i + 1];
    if (marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc) {
      if (i + 7 > n) return null;
      const height = (b[i + 3] << 8) | b[i + 4];
      const width = (b[i + 5] << 8) | b[i + 6];
      return { kind: "jpeg", width, height, animated: false };
    }
    i += length;
  }
  return null;
}

/** A WebP's size from its first chunk, and every chunk after it for animation. */
function webp(b: Uint8Array): PictureFacts | null {
  const chunk = ascii(b, 12, 4);
  if (b.length < (chunk === "VP8L" ? 25 : 30)) return null;
  let width: number;
  let height: number;
  let animated = false;
  if (chunk === "VP8 ") {
    if (b[23] !== 0x9d || b[24] !== 0x01 || b[25] !== 0x2a) return null;
    width = le16(b, 26) & 0x3fff;
    height = le16(b, 28) & 0x3fff;
  } else if (chunk === "VP8L") {
    if (b[20] !== 0x2f) return null;
    const bits = le32(b, 21);
    width = (bits & 0x3fff) + 1;
    height = ((bits >>> 14) & 0x3fff) + 1;
  } else if (chunk === "VP8X") {
    animated = (b[20] & 0x02) !== 0;
    width = le24(b, 24) + 1;
    height = le24(b, 27) + 1;
  } else {
    return null;
  }
  // the chunks the RIFF header says it holds (a decoder reads no further)
  const last = Math.min(b.length, 8 + le32(b, 4));
  let at = 12;
  while (at + 8 <= last) {
    const type = ascii(b, at, 4);
    const size = le32(b, at + 4);
    if (at + 8 + size > last) return null;
    if (type === "ANIM" || type === "ANMF") animated = true;
    at += 8 + size + (size & 1);
  }
  return { kind: "webp", width, height, animated };
}

/** What a picture's bytes are, or null when they cannot be read as a PNG, JPEG or WebP. */
export function pictureFacts(bytes: Uint8Array): PictureFacts | null {
  const kind = sniffPicture(bytes);
  if (kind === "png") return png(bytes);
  if (kind === "jpeg") return jpeg(bytes);
  if (kind === "webp") return webp(bytes);
  return null;
}

/** Why a picture may not be drawn (null when it may): unreadable, animated or too big. */
export function pictureProblem(facts: PictureFacts | null): string | null {
  if (!facts) return "it cannot be read as a PNG, JPEG or WebP picture";
  if (facts.animated) return "it is animated (a theme's pictures are still)";
  if (facts.width < 1 || facts.height < 1) return "it has no size";
  if (Math.max(facts.width, facts.height) > IMAGE_MAX_SIDE || facts.width * facts.height > IMAGE_MAX_PIXELS) {
    return `${facts.width} x ${facts.height} pixels is too big`;
  }
  return null;
}

/** The bytes of a small `data:` picture written into a stylesheet, or null. */
export function dataPictureBytes(address: string): Uint8Array | null {
  const found = /^data:image\/(?:png|jpeg|webp);base64,([A-Za-z0-9+/]*={0,2})$/i.exec(address);
  if (!found) return null;
  try {
    return Uint8Array.from(atob(found[1]), (c) => c.charCodeAt(0));
  } catch {
    return null;
  }
}
