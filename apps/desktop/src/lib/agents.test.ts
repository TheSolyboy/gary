import { describe, expect, it } from "vitest";
import { agentOf, GARY } from "./agents";
import { agentPalette, GARY_COLOUR } from "./quiff";
import { QUIFF_PALETTE } from "./quiffData";
import type { Agent } from "./api";

const merlin: Agent = { ...GARY, id: "merlin", name: "Merlin", colour: "#8f78f0", model: "claude/claude-haiku-5-5" };

describe("Quiff in an agent's colour", () => {
  it("leaves Gary as he always was", () => {
    expect(agentPalette(GARY_COLOUR)).toBe(QUIFF_PALETTE);
    expect(agentPalette(undefined)).toBe(QUIFF_PALETTE);
    expect(agentPalette("not a colour")).toBe(QUIFF_PALETTE);
  });

  it("paints the body and the light shade from one hex, and keeps the eyes and props", () => {
    const p = agentPalette("#8f78f0");
    expect(p.K).toBe(QUIFF_PALETTE.K);
    expect(p.G).toBe(QUIFF_PALETTE.G);
    expect(p.O).toBe("#8F78F0");
    const lum = (hex: string) => parseInt(hex.slice(1, 3), 16) + parseInt(hex.slice(3, 5), 16) + parseInt(hex.slice(5, 7), 16);
    expect(lum(p.L)).toBeGreaterThan(lum(p.O));
  });

  it("lifts a colour too dark to see on the dark ground", () => {
    const p = agentPalette("#101830");
    const value = Math.max(...[1, 3, 5].map((i) => parseInt(p.O.slice(i, i + 2), 16)));
    expect(value).toBeGreaterThan(90);
  });
});

describe("which agent a session is", () => {
  it("finds the agent, and Gary for old sessions and removed agents", () => {
    const list = [{ ...GARY, model: "a/b" }, merlin];
    expect(agentOf(list, "merlin").name).toBe("Merlin");
    expect(agentOf(list, "default").id).toBe("gary");
    expect(agentOf(list, null).model).toBe("a/b");
    expect(agentOf([], undefined)).toBe(GARY);
    expect(agentOf(list, "gone")).toMatchObject({ id: "gone", name: "gone", colour: GARY_COLOUR });
  });
});
