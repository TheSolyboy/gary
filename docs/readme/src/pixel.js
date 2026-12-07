// The pixel layer for the README pictures: the same ordered dither as gary-agent.space.
// Each <canvas data-px="..."> is filled from a soft density field, thresholded with a 4x4 Bayer
// matrix. window.draw(u) paints every canvas at loop position u (0..1), so shoot-readme-art.mjs
// can take the frames of a seamless loop.
(() => {
  const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5].map((v) => (v + 0.5) / 16);
  const th = (x, y) => BAYER[(y & 3) * 4 + (x & 3)];
  const hash = (x, y, s) => {
    let h = (x * 374761393 + y * 668265263 + s * 982451653) | 0;
    h = Math.imul(h ^ (h >>> 13), 1274126177);
    return ((h ^ (h >>> 16)) >>> 0) / 4294967295;
  };
  const TAU = Math.PI * 2;
  const WARM = ["rgba(120,52,14,.6)", "rgba(194,98,28,.75)", "#e2801f", "#ffb35c"];

  // blobs: [cx, cy, rx, ry, strength] in 0..1 of the canvas
  const glow = (blobs, wave = 0.3) => (u, v, t) => {
    let d = 0;
    for (const [cx, cy, rx, ry, a] of blobs) {
      const q = ((u - cx) / rx) ** 2 + ((v - cy) / ry) ** 2;
      if (q < 1) d += a * (1 - q) * (1 - q);
    }
    return d * (1 - wave + wave * Math.sin(t * TAU + u * 9 - v * 5));
  };
  // a band that rolls like a wave across the strip
  const wave = (u, v, t) => {
    const line = 0.5 + 0.26 * Math.sin(u * 7 - t * TAU) + 0.12 * Math.sin(u * 17 + t * TAU * 2);
    const k = 1 - Math.abs(v - line) * 3.2;
    return Math.max(0, k) * (0.55 + 0.45 * Math.sin(u * 3 + t * TAU));
  };
  const FIELDS = {
    banner: glow([[0.2, 0.45, 0.34, 0.75, 1], [0.26, 0.4, 0.14, 0.3, 0.5], [1, 1.1, 0.5, 0.7, 0.55], [0.75, -0.1, 0.3, 0.4, 0.25]]),
    hero: glow([[0.5, 0.55, 0.42, 0.5, 0.85], [0.47, -0.05, 0.16, 0.3, 0.6], [0.02, 1.05, 0.3, 0.5, 0.7], [1, 1.05, 0.3, 0.5, 0.6], [0.14, 0.2, 0.13, 0.3, 0.5]], 0),
    card: glow([[0.55, -0.1, 0.7, 0.75, 0.9], [0.1, 1.1, 0.5, 0.6, 0.6], [0.95, 0.9, 0.3, 0.5, 0.35]]),
    wave,
  };

  const cvs = [...document.querySelectorAll("canvas[data-px]")].map((cv) => {
    const cell = +cv.dataset.cell || 6, r = cv.getBoundingClientRect(), d = 2;
    cv.width = r.width * d; cv.height = r.height * d;
    return { cv, ctx: cv.getContext("2d"), cell: cell * d, w: Math.ceil(r.width / cell), h: Math.ceil(r.height / cell), f: FIELDS[cv.dataset.px], gap: +(cv.dataset.gap || 0.78) };
  });
  window.draw = (t = 0) => {
    for (const { cv, ctx, cell, w, h, f, gap } of cvs) {
      ctx.clearRect(0, 0, cv.width, cv.height);
      const frame = Math.floor(t * 24), sz = Math.max(1, cell * gap);
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
        let v = f(x / w, y / h, t);
        if (v <= 0.01) continue;
        v += (hash(x, y, frame) - 0.5) * 0.14;
        if (v <= th(x, y)) continue;
        ctx.fillStyle = WARM[Math.min(3, (v * 3.6) | 0)];
        ctx.fillRect(x * cell, y * cell, sz, sz);
      }
    }
    if (window.scene) window.scene(t);
  };
  window.draw(0);
})();
