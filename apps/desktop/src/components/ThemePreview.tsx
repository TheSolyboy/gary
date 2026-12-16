/**
 * A theme's live preview: a sliver of the app (a bit of rail, a glass panel with a heading, text
 * and muted text, status chips, a row of dot-chart cells, the main button and a link) drawn from
 * that theme's own values. The same picture as the website's gallery (gary-site
 * static/themes.js), so a theme looks the same in both places.
 *
 * Everything is scoped to the card: the theme's values go onto the preview's own element as
 * custom properties with `style.setProperty`, after lib/theme.ts has checked their shape, so
 * twenty cards show twenty looks at once and none of them touches the app's own look.
 */

import { useLayoutEffect, useRef } from "react";
import { checkTheme, contrast, rgbOf, type Theme } from "../lib/theme";

const SANS: Record<string, string> = {
  jakarta: "var(--font-jakarta)",
  system: "var(--font-system)",
  serif: "var(--font-serif)",
};
const MONO: Record<string, string> = { geist: "var(--font-geist)", system: "var(--font-sysmono)" };
const DOTS = [1, 2, 1, 3, 4, 2, 3, 4, 4, 3, 2, 4, 3, 5, 4, 3];

function rgba(hex: string, alpha: number): string {
  return `rgba(${rgbOf(hex).join(", ")}, ${alpha})`;
}

/** The custom properties of one preview, from a checked theme. */
export function previewVariables(theme: Theme): Record<string, string> {
  const c = theme.colors;
  const mono = MONO[theme.fonts.mono];
  const sans = theme.fonts.sans === "mono" ? mono : SANS[theme.fonts.sans];
  const vars: Record<string, string> = {};
  for (const [key, value] of Object.entries(c)) vars[`--p-${key}`] = value;
  vars["--p-glass"] = rgba(c.panel, theme.glass.opacity);
  vars["--p-line"] = rgba(c.text, 0.14);
  for (const key of ["accent", "ok", "wait", "err"] as const) vars[`--p-${key}-a`] = rgba(c[key], 0.18);
  vars["--p-blur"] = `${theme.glass.blur}px`;
  vars["--p-rc"] = `${theme.radius.control}px`;
  vars["--p-rk"] = `${theme.radius.card}px`;
  vars["--p-px"] = String(theme.pixels.glow);
  vars["--p-glowc"] = rgba(c.glow, 0.85);
  const accent = rgbOf(c.accent);
  vars["--p-on"] = contrast(accent, [11, 11, 11]) >= contrast(accent, [255, 255, 255]) ? "#0b0b0b" : "#ffffff";
  vars["--p-sans"] = sans;
  vars["--p-mono"] = mono;
  vars["--p-display"] =
    theme.fonts.display === "mono" ? mono : theme.fonts.display === "sans" ? sans : "var(--font-doto)";
  return vars;
}

export function ThemePreview({ theme, name, small, own }: { theme: unknown; name: string; small?: boolean; own?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const checked = checkTheme(theme, own);
  const key = checked ? JSON.stringify(checked) : "";
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || !checked) return;
    for (const [prop, value] of Object.entries(previewVariables(checked))) el.style.setProperty(prop, value);
    // the theme's values only; the key says when they changed
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  if (!checked) {
    return (
      <div className="thm-pv bad" data-testid="theme-preview">
        No preview
      </div>
    );
  }
  return (
    <div
      ref={ref}
      className={`thm-pv${small ? " small" : ""}`}
      data-scheme={checked.scheme}
      role="img"
      aria-label={`A preview of the theme ${name}, drawn from its own colours`}
      data-testid="theme-preview"
    >
      <span className="thm-pv-glow" />
      <div className="thm-pv-rail">
        {["", "on", "", ""].map((on, i) => (
          <i key={i} className={on} />
        ))}
      </div>
      <div className="thm-pv-panel">
        <div className="thm-pv-head">
          <b>This morning</b>
          <span>12</span>
        </div>
        <p className="thm-pv-t">Read 12 pages, saved 3 memories.</p>
        <p className="thm-pv-m">Next run 07:30, market brief</p>
        <div className="thm-pv-chips">
          <span className="ok">done</span>
          <span className="wait">queued</span>
          <span className="err">failed</span>
        </div>
        <div className="thm-pv-dots">
          {DOTS.map((n, i) => (
            <i key={i} className={`d${n}`} />
          ))}
        </div>
        <div className="thm-pv-foot">
          <span className="thm-pv-btn">Approve</span>
          <span className="thm-pv-link">See details</span>
        </div>
      </div>
    </div>
  );
}
