// @vitest-environment jsdom
import { cleanup, fireEvent, render, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { Jobs } from "../screens/Jobs";
import type { Job } from "./api";
import { clearCache } from "./cache";
import { GaryProvider } from "./context";
import { deliveryShort, deliveryText } from "./strings";

// Where a job sends its answer, and when it tells at all (API 44): the list, the card, the editor,
// and what an older Gary is asked and sent.

let n = 0;
const app = { id: "o1", name: "App" };
const job = (over: Partial<Job> = {}): Job => ({
  id: "watch",
  name: "Watch",
  schedule: "0 7 * * *",
  prompt: "look",
  model: null,
  cwd: "",
  enabled: true,
  created_at: 1,
  next_run_at: null,
  last_run_at: null,
  last_run: null,
  kind: "agent",
  deliver: "inbox",
  push: true,
  ...over,
});
const targets = {
  orchestrators: [app],
  sessions: [
    { id: "s1", name: "Router", orchestrator: null },
    { id: "s2", name: "Build", orchestrator: app },
  ],
};

function screen(jobs: Job[], api = 44) {
  const sent: { method: string; path: string; body: Record<string, unknown> }[] = [];
  const asked: string[] = [];
  const fetchImpl = async (url: string | URL | Request, init?: RequestInit) => {
    const at = new URL(String(url));
    let body: unknown = { jobs, scripts: [], ...(at.search ? { targets } : {}) };
    if (init?.method && init.method !== "GET") {
      sent.push({ method: init.method, path: at.pathname, body: JSON.parse(String(init.body)) });
      body = jobs[0] ?? job();
    } else asked.push(at.pathname + at.search);
    if (at.pathname.endsWith("/runs")) body = { runs: [] };
    if (at.pathname === "/v1/status") body = { model: "local/large" };
    if (at.pathname === "/v1/agents") body = { agents: [] };
    if (at.pathname === "/v1/orchestrators") body = { orchestrators: [app] };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  };
  const view = render(
    <GaryProvider
      connection={{ url: `http://places${++n}.test`, token: "t" } as never}
      health={{ status: "ok", version: "1", api } as never}
      status={{ model: "local/large" } as never}
      onDisconnect={() => undefined}
      fetchImpl={fetchImpl as never}
    >
      <Jobs go={() => undefined} />
    </GaryProvider>,
  );
  return { ...view, sent, asked };
}

beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as never;
});
afterEach(() => {
  cleanup();
  clearCache();
});

describe("where a job sends its answer", () => {
  it("in words, on the card and in the list", () => {
    const gone = { name: "Build", gone: true };
    expect(deliveryText("session", { name: "Build" })).toBe("Build");
    expect(deliveryText("session", { ...gone, orchestrator: app })).toBe('App, since the session "Build" was deleted');
    expect(deliveryText("session", { ...gone, orchestrator: null })).toBe('the Inbox, since the session "Build" was deleted');
    expect(["inbox", "silent", undefined].map((d) => deliveryShort(d))).toEqual(["Inbox", "nowhere", "Inbox"]);
    expect(deliveryShort("main", app)).toBe("App");
    expect(deliveryShort("session", gone)).toBe("Build (deleted)");
  });

  it("a new job goes to a session, and tells only if", async () => {
    const { getByTestId, getByLabelText, container, findByRole, sent } = screen([]);
    fireEvent.click(getByTestId("new-job"));
    const select = getByTestId("job-to-select") as HTMLSelectElement;
    await findByRole("option", { name: "Build (App)" });
    await findByRole("option", { name: "App" });
    expect([...select.options].map((o) => o.value)).toEqual(["inbox", "main:o1", "session:s1", "session:s2", "silent"]);
    fireEvent.change(container.querySelector("#job-name")!, { target: { value: "Watch" } });
    fireEvent.change(container.querySelector("#job-prompt")!, { target: { value: "look" } });
    fireEvent.change(getByLabelText("Tell only if"), { target: { value: "it is down" } });
    fireEvent.change(select, { target: { value: "session:s2" } });
    expect(select.value).toBe("session:s2");
    fireEvent.click(getByTestId("save-job"));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0].body).toMatchObject({ deliver: "session", deliver_to: "s2", only_if: "it is down" });
  });

  it("a job whose session was deleted says so, keeps it, and can be moved to the Inbox", async () => {
    const to = { id: "s9", name: "Old", gone: true, orchestrator: null };
    const { findByTestId, getByTestId, sent } = screen([job({ deliver: "session", deliver_to: to, only_if: "it is down" })]);
    expect((await findByTestId("job-to")).textContent).toBe("to Old (deleted)");
    expect((await findByTestId("job-only-if")).textContent).toBe("it is down");
    fireEvent.click(getByTestId("edit-job"));
    const select = getByTestId("job-to-select") as HTMLSelectElement;
    expect(select.value).toBe("session:s9");
    fireEvent.click(getByTestId("save-job"));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0].body).toMatchObject({ deliver: "session", deliver_to: "s9", only_if: "it is down" });
    fireEvent.click(await findByTestId("edit-job"));
    fireEvent.change(getByTestId("job-to-select"), { target: { value: "inbox" } });
    fireEvent.click(getByTestId("save-job"));
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1].body.deliver).toBe("inbox");
    expect(sent[1].body).not.toHaveProperty("deliver_to");
  });

  it("an older Gary is not asked for sessions, nor sent a condition", async () => {
    const { getByTestId, findByRole, queryByLabelText, container, sent, asked } = screen([], 43);
    fireEvent.click(getByTestId("new-job"));
    await findByRole("option", { name: "App" });
    expect(within(getByTestId("job-to-select")).queryByRole("option", { name: "Router" })).toBeNull();
    expect(queryByLabelText("Tell only if")).toBeNull();
    fireEvent.change(container.querySelector("#job-name")!, { target: { value: "Watch" } });
    fireEvent.change(container.querySelector("#job-prompt")!, { target: { value: "look" } });
    fireEvent.click(getByTestId("save-job"));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0].body).not.toHaveProperty("only_if");
    expect(asked.some((path) => path.includes("targets"))).toBe(false);
  });
});
