// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { MadePanel } from "../components/Made";
import { DeleteOrchestrator, NewOrchestrator, OrchestratorPane, OrchestratorSettings } from "../components/Orchestrators";
import { places } from "../components/Shell";
import type { GaryClient, Orchestrator, SessionSummary, WireEvent } from "./api";
import { cacheKey, clearCache, invalidate } from "./cache";
import { GaryProvider } from "./context";
import { allMade, madeEvent, panelOf, resolvedText, useMade, type MadeSession, type MadeState } from "./made";
import { lastOrchestrator, ofOrchestrator, sessionsOf, useOrchestrators, waitingIn } from "./orchestrators";
import { deliveryText } from "./strings";

// Orchestrators (API 40): one store of them for the window, each with sessions of its own, and
// what the dialogs send.

const one = (id: string, over: Partial<Orchestrator> = {}): Orchestrator => ({
  id,
  name: id[0].toUpperCase() + id.slice(1),
  archived: false,
  instructions: "",
  folder: null,
  session_model: null,
  session_effort: null,
  model: "local/big",
  effort: null,
  counts: { waiting: 0, working: 0, idle: 0, resolved: 0 },
  unread: false,
  unread_error: false,
  running: false,
  last_activity: 10,
  status: "",
  created_at: 1,
  ...over,
});
const session = (id: string, over: Partial<MadeSession> = {}): MadeSession => ({
  id,
  title: id,
  agent: "gary",
  state: "idle",
  waiting_on: null,
  status: "",
  last_activity: 1,
  queued: 0,
  ...over,
});

let n = 0;
/** A client of a daemon of its own, so no test sees another's list. */
function fake(list: Orchestrator[], over: Record<string, unknown> = {}) {
  const asked: string[] = [];
  const client = {
    base: `http://gary${++n}.test`,
    orchestrators: async () => (asked.push("list"), { orchestrators: list }),
    config: async () => (asked.push("config"), { orchestrator: { enabled: true } }),
    orchestratorSessions: async (id: string) => (
      asked.push(id), { waiting: [], working: [], idle: [session(`${id}-1`)], resolved: [], artifacts: [] }
    ),
    ...over,
  } as unknown as GaryClient;
  return { client, asked };
}

beforeAll(() => {
  HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext;
});
beforeEach(() => clearCache());
afterEach(cleanup);

describe("the list of them", () => {
  it("is asked for once for everyone, and again when a session changed", async () => {
    const { client, asked } = fake([one("house", { counts: { waiting: 2, working: 0, idle: 0, resolved: 1 } }), one("old", { archived: true })]);
    const rail = renderHook(() => useOrchestrators(client, 40, 60_000));
    const home = renderHook(() => useOrchestrators(client, 40, 60_000));
    await waitFor(() => expect(rail.result.current.loaded).toBe(true));
    expect(home.result.current.list.map((o) => o.id)).toEqual(["house"]);
    expect(home.result.current.archived.map((o) => o.id)).toEqual(["old"]);
    expect(waitingIn(rail.result.current.list)).toBe(2);
    expect(sessionsOf(rail.result.current.list[0])).toBe(3);
    expect(asked).toEqual(["list"]);
    act(() => invalidate(cacheKey(client, "sessions")));
    await waitFor(() => expect(asked.length).toBeGreaterThan(1));
  });

  it("empty says whether the feature is off, and an older Gary is not asked", async () => {
    const none = fake([]);
    const shown = renderHook(() => useOrchestrators(none.client, 40, 60_000));
    await waitFor(() => expect(shown.result.current.loaded).toBe(true));
    expect(shown.result.current.off).toBe(false);
    const hidden = fake([], { config: async () => ({ orchestrator: { enabled: false } }) });
    const off = renderHook(() => useOrchestrators(hidden.client, 40, 60_000));
    await waitFor(() => expect(off.result.current.off).toBe(true));
    const old = fake([]);
    expect(renderHook(() => useOrchestrators(old.client, 39, 60_000)).result.current.off).toBe(true);
    expect(old.asked).toEqual([]);
  });

  it("is a place in the side bar from API 40; Gary's page is it before that", () => {
    const names = (api: number, name: string | null) => places(api, name).map((p) => `${p.route.name}:${p.label}`);
    expect(names(40, "Orchestrators")).toContain("orchestrators:Orchestrators");
    expect(names(39, "Gary")).toContain("gary:Gary");
    expect(names(40, null).some((p) => p.startsWith("orchestrators"))).toBe(false);
  });

  it("opens the one used last, or the last active", () => {
    const list = [one("house"), one("garden")];
    expect(lastOrchestrator(list)?.id).toBe("house");
    expect(lastOrchestrator([])).toBeNull();
  });
});

describe("their sessions", () => {
  it("are no chats of the owner's, whatever a list kept from before says", () => {
    const row = (over: Partial<SessionSummary>) => over as SessionSummary;
    expect(ofOrchestrator(row({ orchestrator: true }))).toBe(true);
    expect(ofOrchestrator(row({ made_by: "orchestrator" }))).toBe(true);
    expect(ofOrchestrator(row({ orchestrator_ref: { id: "m", name: "House" } }))).toBe(true);
    expect(ofOrchestrator(row({ made_by: "owner", orchestrator: false, orchestrator_ref: null }))).toBe(false);
  });

  it("stay with their own: each has a panel, and live news goes to the one it is of", async () => {
    const { client } = fake([one("house"), one("garden")]);
    const list = renderHook(() => useOrchestrators(client, 40, 60_000));
    await waitFor(() => expect(list.result.current.loaded).toBe(true));
    const house = renderHook(() => useMade(client, 40, 60_000, 0, "house"));
    const garden = renderHook(() => useMade(client, 40, 60_000, 0, "garden"));
    await waitFor(() => expect(house.result.current.loaded && garden.result.current.loaded).toBe(true));
    expect(allMade(house.result.current).map((s) => s.id)).toEqual(["house-1"]);
    expect(allMade(garden.result.current).map((s) => s.id)).toEqual(["garden-1"]);
    const news = { type: "orchestrator_sessions", seq: 1, waiting: [session("x", { state: "waiting" })], working: [], idle: [], resolved: [], artifacts: [] };
    act(() => madeEvent(client, news as unknown as WireEvent, "garden"));
    expect(allMade(garden.result.current).map((s) => s.id)).toEqual(["x"]);
    expect(allMade(house.result.current).map((s) => s.id)).toEqual(["house-1"]);
    // the list says the same number, without asking
    expect(list.result.current.list.find((o) => o.id === "garden")?.counts.waiting).toBe(1);
    // no orchestrator open: nothing is asked for
    expect(renderHook(() => useMade(client, 40, 60_000)).result.current.hidden).toBe(true);
  });

  it("an older Gary's panel has nothing resolved and no artifacts", () => {
    expect(panelOf({ waiting: [], working: [], idle: [] })).toMatchObject({ resolved: [], artifacts: [] });
    expect(resolvedText("owner", "House")).toBe("You resolved it");
    expect(resolvedText("orchestrator", "House")).toBe("House resolved it");
    expect(resolvedText("time", "House")).toBe("Resolved after a week without activity");
  });

  it("a job says which one it delivers to", () => {
    expect(deliveryText("main", { name: "House" })).toBe("House");
    expect(deliveryText("main")).toBe("the orchestrator");
  });
});

// --- on screen --------------------------------------------------------------------------------

interface Sent {
  method: string;
  path: string;
  body: Record<string, unknown> | undefined;
}
/** A daemon that takes what is sent; `refuse` answers a path with an error. */
function screen(children: ReactNode, answer: (sent: Sent) => [number, unknown] = () => [200, {}]) {
  const sent: Sent[] = [];
  const fetchImpl = async (url: string | URL | Request, init?: RequestInit) => {
    const path = new URL(String(url)).pathname;
    const call = { method: init?.method ?? "GET", path, body: init?.body ? JSON.parse(String(init.body)) : undefined };
    if (call.method !== "GET") sent.push(call);
    const [status, body] = path === "/v1/agents" ? [200, { agents: [] }] : answer(call);
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  };
  const view = render(
    <GaryProvider
      connection={{ url: `http://screen${++n}.test`, token: "t" } as never}
      health={{ status: "ok", version: "1", api: 40 } as never}
      status={{ model: "local/large" } as never}
      onDisconnect={() => undefined}
      fetchImpl={fetchImpl as never}
    >
      {children}
    </GaryProvider>,
  );
  return { ...view, sent };
}
const nothing = () => undefined;

describe("on screen", () => {
  it("a new one needs a name only; it has a model of its own, Auto is no model, and a refusal is said", async () => {
    let made: Orchestrator | null = null;
    let taken = true;
    const { getByTestId, sent, findByTestId } = screen(<NewOrchestrator onClose={nothing} onMade={(o) => (made = o)} />, () =>
      taken ? [409, { error: "There is one called House already." }] : [201, one("house")],
    );
    expect(getByTestId("orchestrator-session-model").textContent).toBe("Auto");
    expect(getByTestId("orchestrator-model").getAttribute("title")).toBe("local/large");
    expect((getByTestId("orchestrator-create") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(getByTestId("orchestrator-name"), { target: { value: " House " } });
    fireEvent.click(getByTestId("orchestrator-create"));
    expect((await findByTestId("orchestrator-problem")).textContent).toBe("There is one called House already.");
    taken = false;
    fireEvent.change(getByTestId("orchestrator-folder"), { target: { value: "/srv/house" } });
    fireEvent.click(getByTestId("orchestrator-create"));
    await waitFor(() => expect(made?.id).toBe("house"));
    expect(sent.map((s) => s.body)).toEqual([
      { name: "House", model: "local/large" },
      { name: "House", folder: "/srv/house", model: "local/large" },
    ]);
  });

  it("a text is saved when its field is left, and one that is refused keeps the dialog open", async () => {
    let closed = 0;
    let bad = true;
    const kept = {};
    const { getByTestId, sent, findByTestId } = screen(
      <OrchestratorSettings one={one("house")} onClose={() => closed++} ask={nothing} />,
      ({ body }) => (body?.folder && bad ? [400, { error: "No such folder: /nope" }] : [200, one("house", { ...kept, ...(Object.assign(kept, body) as object) })]),
    );
    fireEvent.blur(getByTestId("orchestrator-name")); // nothing changed
    fireEvent.change(getByTestId("orchestrator-instructions"), { target: { value: "Paint nothing." } });
    fireEvent.blur(getByTestId("orchestrator-instructions"));
    await findByTestId("orchestrator-saved");
    fireEvent.change(getByTestId("orchestrator-folder"), { target: { value: "/nope" } });
    fireEvent.click(getByTestId("orchestrator-settings-close"));
    expect((await findByTestId("problem-folder")).textContent).toBe("No such folder: /nope");
    expect(closed).toBe(0);
    bad = false;
    fireEvent.click(getByTestId("orchestrator-settings-close"));
    await waitFor(() => expect(closed).toBe(1));
    expect(sent[0]).toEqual({ method: "PATCH", path: "/v1/orchestrators/house", body: { instructions: "Paint nothing." } });
    expect(sent[1].body).toEqual({ folder: "/nope" });
  });

  it("deleting says how many sessions go, and does it once asked", async () => {
    let gone = 0;
    const counts = { waiting: 1, working: 0, idle: 2, resolved: 4 };
    const { getByTestId, sent } = screen(<DeleteOrchestrator one={one("house", { counts })} onClose={nothing} onDeleted={() => gone++} />, () => [
      200,
      { deleted: true, sessions: 7 },
    ]);
    expect(getByTestId("delete-orchestrator").textContent).toContain("its 7 sessions go with it");
    expect(sent).toEqual([]);
    fireEvent.click(getByTestId("delete-orchestrator-confirm"));
    await waitFor(() => expect(gone).toBe(1));
    expect(sent).toEqual([{ method: "DELETE", path: "/v1/orchestrators/house", body: undefined }]);
  });

  it("a row says what it does, how many wait, and a failure is no silence", () => {
    const list = [
      one("house", { status: "Two things left.", counts: { waiting: 2, working: 0, idle: 0, resolved: 0 } }),
      one("garden", { unread: true, unread_error: true }),
      one("boat"),
    ];
    const { getAllByTestId, getByTestId } = screen(
      <OrchestratorPane state={{ list, archived: [], off: false, loaded: true, error: null }} current="house" open={nothing} ask={nothing} />,
    );
    const rows = getAllByTestId("orchestrator-row").map((row) => row.textContent);
    expect(rows[0]).toContain("Two things left.");
    expect(getByTestId("orchestrator-waits").getAttribute("aria-label")).toBe("2 sessions wait on you");
    expect(rows[1]).toContain("Its last turn failed");
    expect(rows[2]).toContain("Nothing yet");
  });

  it("the panel folds the resolved away, resolves from the menu, and calls a failure one", async () => {
    const made: MadeState = {
      waiting: [session("lost", { state: "waiting", status: "no credit left", unread: true, unread_error: true })],
      working: [session("busy", { state: "working", model: "local/small", status: "running a command" })],
      idle: [session("done", { status: "All painted." })],
      resolved: [session("past", { state: "resolved", resolved_by: "orchestrator" } as never)],
      artifacts: [1, 2, 3, 4].map((i) => ({ id: `a${i}`, title: `Plan ${i}`, kind: "markdown", session: "done", updated_at: i })),
      main: null,
      hidden: false,
      loaded: true,
    };
    const opened: string[] = [];
    const panel = (
      <MadePanel made={made} name="House" several current={null} front tab="sessions" setTab={nothing} open={nothing} openArtifact={(id) => opened.push(id)} onClose={nothing} />
    );
    const { getAllByTestId, getByTestId, getByLabelText, queryByText, sent } = screen(panel);
    expect(getByLabelText("ended with an error")).toBeTruthy();
    expect(getByTestId("made-artifacts").compareDocumentPosition(getAllByTestId("made-group")[0]) & 4).toBeTruthy(); // over the groups
    expect(getAllByTestId("made-artifact")).toHaveLength(3);
    fireEvent.click(getByTestId("artifacts-more"));
    fireEvent.click(getAllByTestId("made-artifact")[3]);
    expect(opened).toEqual(["a4"]);
    expect(getAllByTestId("made-model").map((m) => m.textContent)).toEqual([expect.stringContaining("small")]);
    expect(queryByText("House resolved it")).toBeNull();
    fireEvent.click(getByTestId("made-resolved"));
    expect(queryByText("House resolved it")).toBeTruthy();
    const menus = getAllByTestId("made-more-menu");
    fireEvent.click(menus[2]);
    expect(getByTestId("made-resolve").textContent).toBe("Resolve");
    fireEvent.click(getByTestId("made-resolve"));
    fireEvent.click(menus[3]);
    expect(getByTestId("made-resolve").textContent).toBe("Reopen");
    fireEvent.click(getByTestId("made-resolve"));
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent.map((s) => [s.path, s.body?.resolved])).toEqual([
      ["/v1/sessions/done/resolve", true],
      ["/v1/sessions/past/resolve", false],
    ]);
  });
});
