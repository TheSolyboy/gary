// @vitest-environment jsdom
import { cleanup, fireEvent, render, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { Jobs } from "../screens/Jobs";
import { clearCache } from "./cache";
import { GaryProvider } from "./context";

// Deleting a job: its chats go only when that is chosen, the page says where they are when they
// stay, and those in no other list are listed here (API 46).

let n = 0;
const JOB = {
  id: "night", name: "Night", schedule: "0 3 * * *", prompt: "look", model: null, cwd: "", enabled: true,
  created_at: 1, next_run_at: null, last_run_at: null, last_run: null, kind: "agent", deliver: "silent", push: true,
};
const chat = (id: string) => ({ id, title: "Night", profile: "default", model: "m", cwd: "", created_at: 1, updated_at: 2, effort: null, job: "night" });

function screen({ chats, left = [], api = 46 }: { chats?: number; left?: string[]; api?: number }) {
  const deleted: string[] = [];
  const asked: string[] = [];
  const opened: unknown[] = [];
  let there = left;
  const fetchImpl = async (url: string | URL | Request, init?: RequestInit) => {
    const at = new URL(String(url));
    asked.push(at.pathname);
    let body: unknown = { jobs: [{ ...JOB, ...(chats === undefined ? {} : { chats }) }], scripts: [] };
    if (init?.method === "DELETE") {
      deleted.push(at.pathname + at.search);
      there = there.filter((id) => !at.pathname.endsWith(id));
      body = {};
    } else if (at.pathname === "/v1/job-chats") body = { chats: there.map(chat), total: there.length };
    else if (at.pathname.endsWith("/runs")) body = { runs: [] };
    else if (at.pathname === "/v1/agents") body = { agents: [] };
    else if (at.pathname === "/v1/orchestrators") body = { orchestrators: [] };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  };
  const view = render(
    <GaryProvider
      connection={{ url: `http://chats${++n}.test`, token: "t" } as never}
      health={{ status: "ok", version: "1", api } as never}
      status={{ model: "local/large" } as never}
      onDisconnect={() => undefined}
      fetchImpl={fetchImpl as never}
    >
      <Jobs go={(route) => opened.push(route)} />
    </GaryProvider>,
  );
  return { ...view, deleted, asked, opened };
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

describe("deleting a job", () => {
  it("offers its chats too, and says where they are when they stay", async () => {
    const s = screen({ chats: 3 });
    fireEvent.click(await s.findByTestId("delete-job"));
    expect(s.getByTestId("job-delete-says").textContent).toContain("Chats without a job");
    expect(s.getByTestId("job-delete-confirm").textContent).toBe("Delete, keep the chats");
    fireEvent.click(s.getByTestId("job-delete-chats"));
    await waitFor(() => expect(s.deleted).toEqual(["/v1/jobs/night?chats=1"]));
  });

  it("keeps them otherwise", async () => {
    const s = screen({ chats: 1 });
    fireEvent.click(await s.findByTestId("delete-job"));
    expect(s.getByTestId("job-delete-chats").textContent).toBe("Delete with its chat");
    fireEvent.click(s.getByTestId("job-delete-confirm"));
    await waitFor(() => expect(s.deleted).toEqual(["/v1/jobs/night"]));
  });

  it("asks nothing about chats when there are none, or an older Gary does not say", async () => {
    const none = screen({ chats: 0 });
    fireEvent.click(await none.findByTestId("delete-job"));
    expect(none.queryByTestId("job-delete-chats")).toBeNull();
    cleanup();
    const old = screen({ api: 45, left: ["a"] });
    fireEvent.click(await old.findByTestId("delete-job"));
    expect(old.queryByTestId("job-delete-chats")).toBeNull();
    expect(old.container.textContent).not.toContain("stay in Chat");
    expect(old.queryByTestId("job-chats")).toBeNull();
    expect(old.asked).not.toContain("/v1/job-chats");
  });
});

describe("chats without a job", () => {
  it("are listed, opened and deleted one by one, after asking", async () => {
    const s = screen({ chats: 0, left: ["c1", "c2"] });
    expect((await s.findAllByTestId("job-chat")).length).toBe(2);
    fireEvent.click(s.getAllByTestId("job-chat")[0].querySelector(".rhead")!);
    expect(s.opened).toEqual([{ name: "chat", id: "c1" }]);
    fireEvent.click(s.getAllByLabelText("Delete the chat Night")[1]);
    expect(s.deleted).toEqual([]);
    fireEvent.click(s.getByTestId("job-chat-delete"));
    await waitFor(() => expect(s.getAllByTestId("job-chat").length).toBe(1));
    expect(s.deleted).toEqual(["/v1/sessions/c2"]);
  });

  it("take no room when there are none", async () => {
    const s = screen({ chats: 0 });
    await s.findByTestId("delete-job");
    expect(s.queryByTestId("job-chats")).toBeNull();
  });
});
