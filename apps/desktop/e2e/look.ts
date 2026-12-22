/**
 * What a pair of eyes would catch on a screenshot, in numbers. Run in the page
 * (`page.evaluate(faults)`); an empty list is good. It looks at every piece of text on screen (in a
 * dialog or a menu when one is open) for: text cut without an ellipsis or squeezed to nothing, the
 * tails of letters cut, words over words, anything outside the window, raw Markdown marks outside
 * the transcript, and a space before a comma, also one a flex gap makes.
 */
export const faults = (): string[] => {
  const out: string[] = [];
  const [W, H] = [innerWidth, innerHeight];
  if (document.documentElement.scrollWidth > W) out.push(`the page scrolls sideways: ${document.documentElement.scrollWidth}`);
  const words: { id: string; text: string; e: Element; l: number; r: number; t: number; b: number }[] = [];
  const over = document.querySelector(".pop.floating") ?? document.querySelector(".dlg, .palette") ?? document;
  for (const e of over.querySelectorAll("*")) {
    if (["STYLE", "SCRIPT", "OPTION"].includes(e.tagName) || e.closest("svg")) continue;
    const own = [...e.childNodes].filter((n) => n.nodeType === 3 && (n.textContent ?? "").trim());
    const style = getComputedStyle(e);
    if (!own.length || style.visibility === "hidden" || style.display === "none" || Number(style.opacity) === 0) continue;
    const range = document.createRange();
    const last = own[own.length - 1] as Text;
    range.setStart(own[0], 0);
    range.setEnd(last, last.length);
    const [t, box] = [range.getBoundingClientRect(), e.getBoundingClientRect()];
    if (!t.width || t.bottom < 0 || t.top > H || t.right < 0 || t.left > W) continue;
    // in a shut drawer, or scrolled out of its list
    const x = Math.min(W - 1, Math.max(0, box.left + box.width / 2));
    const y = Math.min(H - 1, Math.max(0, box.top + box.height / 2));
    const at = document.elementFromPoint(x, y);
    if (!at || !(at === e || e.contains(at) || at.contains(e))) continue;

    const text = own.map((n) => n.textContent).join("").trim();
    const id = `${e.tagName.toLowerCase()}.${String(e.className).replaceAll(" ", ".")} "${text.slice(0, 40)}"`;
    const typed = Boolean(e.closest("textarea, .rich-input"));
    const clipsX = style.overflowX !== "visible";
    const cut = clipsX && e.clientWidth > 0 && e.scrollWidth > e.clientWidth + 1;
    if (box.right > W + 1 || box.left < -1) out.push(`outside: ${id}`);
    if (style.overflowY !== "visible" && style.whiteSpace === "nowrap" && (t.bottom > box.bottom + 1.5 || t.top < box.top - 1.5))
      out.push(`tails cut: ${id}, ${(t.bottom - box.bottom).toFixed(1)} px`);
    if (cut && t.right > box.right + 0.5 && style.textOverflow !== "ellipsis" && !e.closest("pre")) out.push(`cut: ${id}, ${e.clientWidth} of ${e.scrollWidth} px`);
    if (cut && style.textOverflow === "ellipsis" && e.clientWidth < 60) out.push(`squeezed: ${id}, ${e.clientWidth} of ${e.scrollWidth} px`);
    if (!e.closest(".feed .m, pre, code") && !typed && /\*\*|__|^#+ |`/.test(text)) out.push(`markdown: ${id}`);
    if (!typed && / [,.](\s|$)/.test(e.textContent ?? "")) out.push(`space before a comma: ${id}`);
    words.push({ id, text, e, l: Math.max(t.left, box.left), r: clipsX ? Math.min(t.right, box.right) : t.right, t: t.top, b: t.bottom });
  }
  words.forEach((p, i) => {
    for (const q of words.slice(i + 1)) {
      if (p.e.contains(q.e) || q.e.contains(p.e)) continue;
      const wide = Math.min(p.r, q.r) - Math.max(p.l, q.l);
      const high = Math.min(p.b, q.b) - Math.max(p.t, q.t);
      if (wide > 2 && high > 5) out.push(`on top of each other: ${p.id} and ${q.id}`);
      if (/^[,.]/.test(q.text) && high > 5 && q.l - p.r > 1.5 && q.l - p.r < 12) out.push(`space before a comma: ${q.id}`);
    }
  });
  return [...new Set(out)].slice(0, 20);
};
