/**
 * Small pictures made byte by byte, for the tests of lib/pictures.ts and lib/look.ts: only their
 * headers and chunks are real (the checks read nothing else; checksums are left at zero).
 */

const text = (s: string) => Array.from(s, (c) => c.charCodeAt(0));
const be32 = (n: number) => [(n >>> 24) & 255, (n >>> 16) & 255, (n >>> 8) & 255, n & 255];
const le32 = (n: number) => [n & 255, (n >>> 8) & 255, (n >>> 16) & 255, (n >>> 24) & 255];
const le24 = (n: number) => [n & 255, (n >>> 8) & 255, (n >>> 16) & 255];

const pngChunk = (type: string, data: number[]) => [...be32(data.length), ...text(type), ...data, 0, 0, 0, 0];

/** A PNG of `width` x `height`; `animated` adds an acTL (or the chunk named) before its data. */
export function png(width: number, height: number, animated: false | "acTL" | "fcTL" | "fdAT" = false): Uint8Array {
  return new Uint8Array([
    0x89, ...text("PNG\r\n\x1a\n"),
    ...pngChunk("IHDR", [...be32(width), ...be32(height), 8, 6, 0, 0, 0]),
    ...(animated ? pngChunk(animated, [0, 0, 0, 2, 0, 0, 0, 0]) : []),
    ...pngChunk("IDAT", []),
    ...pngChunk("IEND", []),
  ]);
}

const riffChunk = (type: string, data: number[]) => [...text(type), ...le32(data.length), ...data, ...(data.length & 1 ? [0] : [])];
const riff = (chunks: number[]) => new Uint8Array([...text("RIFF"), ...le32(chunks.length + 4), ...text("WEBP"), ...chunks]);

/** A WebP of `width` x `height`: lossless (VP8L), or extended (VP8X) with the animation flag, an
 * ANIM chunk or an ANMF chunk as asked. */
export function webp(width: number, height: number, how: "plain" | "flag" | "anim" | "anmf" | "still-x" = "plain"): Uint8Array {
  if (how === "plain") {
    const bits = (width - 1) | ((height - 1) << 14);
    return riff(riffChunk("VP8L", [0x2f, ...le32(bits), 0]));
  }
  const flags = how === "flag" ? 0x02 : 0;
  const head = riffChunk("VP8X", [flags, 0, 0, 0, ...le24(width - 1), ...le24(height - 1)]);
  const more = how === "anim" ? riffChunk("ANIM", [0, 0, 0, 0, 0, 0]) : how === "anmf" ? riffChunk("ANMF", new Array(16).fill(0)) : riffChunk("VP8L", [0x2f, 0, 0, 0, 0]);
  return riff([...head, ...more]);
}

/** A JPEG whose first frame is `width` x `height`. */
export function jpeg(width: number, height: number): Uint8Array {
  return new Uint8Array([0xff, 0xd8, 0xff, 0xc0, 0, 17, 8, height >> 8, height & 255, width >> 8, width & 255, 3, ...new Array(9).fill(0), 0xff, 0xd9]);
}

/** A `data:` url of some bytes. */
export function dataUrl(type: string, bytes: Uint8Array): string {
  return `data:${type};base64,${btoa(String.fromCharCode(...bytes))}`;
}
