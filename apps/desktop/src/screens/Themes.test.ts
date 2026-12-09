import { describe, expect, it } from "vitest";
import { previewVariables } from "../components/ThemePreview";
import { ApiError } from "../lib/api";
import { DEFAULT_THEME, type ThemeEntry } from "../lib/theme";
import { installErrors, installsText, orderInstalled, repoLink, staleList } from "./Themes";

const entry = (id: string, name: string, problem?: string): ThemeEntry => ({
  id,
  source: id === "gary" ? "builtin" : "market",
  theme: problem ? null : { ...DEFAULT_THEME, name },
  ...(problem ? { problem } : {}),
});

describe("the Themes screen", () => {
  it("lists Gary's own first, then by name, the broken ones last", () => {
    const order = orderInstalled([
      entry("b/zeta", "Zeta"),
      entry("file/broken", "", "not JSON"),
      entry("gary", "Gary"),
      entry("a/alpha", "Alpha"),
    ]).map((t) => t.id);
    expect(order).toEqual(["gary", "a/alpha", "b/zeta", "file/broken"]);
  });

  it("links a theme to GitHub only from parts that look right", () => {
    const sha = "a".repeat(40);
    expect(repoLink("someone/dusk")).toBe("https://github.com/someone/dusk");
    expect(repoLink("someone/themes", "dusk", sha)).toBe(`https://github.com/someone/themes/tree/${sha}/dusk`);
    expect(repoLink("someone/themes", "dusk", "nope")).toBe("https://github.com/someone/themes/tree/HEAD/dusk");
    expect(repoLink("someone/themes", "../../evil")).toBe("https://github.com/someone/themes");
    expect(repoLink("javascript:alert(1)//x/y")).toBeNull();
    expect(repoLink("a/b/c")).toBeNull();
    expect(repoLink(undefined)).toBeNull();
  });

  it("keeps the list from before when the website is down, and the checker's list of a failed install", () => {
    const down = new ApiError("http", "gary-agent.space did not answer.", 502, { error: "x", themes: [{ id: "a/b" }], total: 1, stale: true });
    expect(staleList(down)).toMatchObject({ stale: true, total: 1, error: "gary-agent.space did not answer." });
    expect(staleList(new ApiError("http", "down", 502, { error: "down" }))).toBeNull();
    expect(staleList(new Error("x"))).toBeNull();
    const bad = new ApiError("http", "The theme does not pass the checks.", 422, {
      error: "x",
      errors: ["colors.text: too close to colors.bg to read (contrast 1.1, needs 4.5)", 42],
    });
    expect(installErrors(bad)).toEqual(["colors.text: too close to colors.bg to read (contrast 1.1, needs 4.5)"]);
    expect(installErrors(new ApiError("http", "no", 404))).toEqual([]);
  });

  it("counts installs in words", () => {
    expect(installsText(0)).toBe("No installs yet");
    expect(installsText(1)).toBe("1 install");
    expect(installsText(1234)).toBe("1,234 installs");
  });

  it("draws a preview from the theme's own values only", () => {
    const vars = previewVariables({ ...DEFAULT_THEME, fonts: { sans: "mono", mono: "system", display: "sans" } });
    expect(vars["--p-bg"]).toBe("#0d0a08");
    expect(vars["--p-glass"]).toBe("rgba(40, 30, 24, 0.55)");
    expect(vars["--p-rc"]).toBe("10px");
    expect(vars["--p-sans"]).toBe("var(--font-sysmono)");
    expect(vars["--p-display"]).toBe("var(--font-sysmono)");
    // text on the accent: whichever of near-black and white reads better
    expect(vars["--p-on"]).toBe("#0b0b0b");
    expect(previewVariables({ ...DEFAULT_THEME, colors: { ...DEFAULT_THEME.colors, accent: "#1f3a8a" } })["--p-on"]).toBe(
      "#ffffff",
    );
    for (const value of Object.values(vars)) expect(value).not.toMatch(/url|expression|;|\}/i);
  });
});
