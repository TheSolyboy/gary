// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { pcLine, type PcState } from "../lib/pcs";

const request = vi.fn();
const client = { request };
vi.mock("../lib/context", () => ({ useGary: () => ({ client }) }));
const { PcSettings } = await import("./PcSettings");

const STATE: PcState = {
  nodes: [
    { id: "a", name: "desk", os: "windows", online: true, default: true, paired_at: 0 },
    { id: "b", name: "laptop", os: "macos", online: false, default: false, paired_at: 0 },
  ],
  pairing: [{ id: "c", name: "shed", os: "linux", expires_in: 500 }],
};

beforeEach(() => void request.mockReset().mockResolvedValue(STATE));
afterEach(cleanup);

it("pairs with the code, and lists, picks and removes", async () => {
  render(<PcSettings />);
  await waitFor(() => expect(screen.getAllByTestId("pc-row")).toHaveLength(2));
  const pair = screen.getByText("Pair") as HTMLButtonElement;
  expect(pair.disabled).toBe(true);
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "012 345" } });
  fireEvent.click(pair);
  expect(request).toHaveBeenLastCalledWith("POST", "/v1/nodes/c/confirm", { code: "012 345" });
  fireEvent.click(screen.getByText("Make default"));
  expect(request).toHaveBeenLastCalledWith("PATCH", "/v1/nodes/b", { default: true });
  request.mockRejectedValueOnce(new Error("That is not the code the PC shows."));
  fireEvent.click(screen.getByLabelText("Remove desk"));
  expect(request).toHaveBeenLastCalledWith("DELETE", "/v1/nodes/a");
  await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("not the code"));
  // a browser cannot open the PC's own window
  expect(screen.queryByTestId("pcs-this")).toBeNull();
});

it("says which PC this is only when it knows", () => {
  expect(STATE.nodes.map((pc) => pcLine(pc, "b"))).toEqual(["Windows, online", "This PC, macOS, offline"]);
  expect(pcLine(STATE.nodes[0])).toBe("Windows, online");
});
