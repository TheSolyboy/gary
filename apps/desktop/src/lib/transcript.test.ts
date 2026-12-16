import { describe, expect, it } from "vitest";
import type { StoredMessage, WireEvent } from "./api";
import { ApiError } from "./api";
import { followTurn } from "./follow";
import {
  answeredBy,
  answerApproval,
  answerModels,
  autoAnswerModels,
  applyEvent,
  approvalFailed,
  beforeRunningTurn,
  emptyTranscript,
  findingGroups,
  findingPlace,
  fromMessages,
  GROUP_FROM,
  groupDoing,
  groupSummary,
  pendingApprovals,
  visibleRows,
  startTurn,
  toolCounts,
  type ToolRow,
  type Transcript,
} from "./transcript";
import { JOB_PREFIX, SUMMARY_PREFIX } from "./strings";

let seq = 0;
function ev(type: string, fields: Record<string, unknown> = {}): WireEvent {
  seq += 1;
  return { type, seq, ...fields };
}

function apply(t: Transcript, events: WireEvent[]): Transcript {
  return events.reduce((acc, e) => applyEvent(acc, e, 1000), t);
}

describe("a live turn", () => {
  it("streams text, tool rows and usage into one Gary answer", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "list the files");
    expect(t.running).toBe(true);
    t = apply(t, [
      ev("memory_recalled", { ms: 320, results: 5, outcome: "ok" }),
      ev("text_delta", { text: "Let me " }),
      ev("text_delta", { text: "look." }),
      ev("step_usage", { input_tokens: 10, output_tokens: 5, cache_read_tokens: 100, cache_write_tokens: 0 }),
      ev("tool_started", { id: "t1", name: "terminal", summary: "ls -la" }),
      ev("tool_finished", { id: "t1", name: "terminal", is_error: false, seconds: 0.4, preview: "total 8\n..." }),
      ev("text_delta", { text: "Two files." }),
      ev("turn_done", { stop_reason: "end_turn" }),
      ev("stream_end"),
    ]);
    expect(t.items.map((i) => i.kind)).toEqual(["user", "recall", "text", "tools", "text"]);
    expect(t.items[2]).toMatchObject({ text: "Let me look." });
    expect(t.items[3]).toMatchObject({
      tools: [{ id: "t1", name: "terminal", summary: "ls -la", status: "ok", seconds: 0.4, preview: "total 8" }],
    });
    expect(t.running).toBe(false);
    expect(t.seq).toBe(9);
    expect(t.contextTokens).toBe(115);
  });

  it("keeps old objects unchanged so React sees what changed", () => {
    seq = 0;
    const before = startTurn(emptyTranscript(), "hi");
    const after = applyEvent(before, ev("text_delta", { text: "x" }));
    expect(before.items).toHaveLength(1);
    expect(after.items).toHaveLength(2);
  });

  it("ignores events it has already drawn, so attaching again is safe", () => {
    seq = 0;
    const first = [ev("text_delta", { text: "A" }), ev("text_delta", { text: "B" })];
    let t = apply(startTurn(emptyTranscript(), "q"), first);
    t = apply(t, [first[0], first[1], ev("text_delta", { text: "C" })]);
    expect(t.items[1]).toMatchObject({ text: "ABC" });
  });

  it("shows errors and stop reasons", () => {
    seq = 0;
    const t = apply(startTurn(emptyTranscript(), "q"), [
      ev("turn_done", { stop_reason: "max_tokens", detail: null }),
      ev("turn_error", { message: "APIError: overloaded" }),
      ev("stream_end"),
    ]);
    expect(t.items.slice(1)).toMatchObject([
      { kind: "notice", tone: "muted", text: "Stopped (max_tokens)" },
      { kind: "notice", tone: "error", text: "APIError: overloaded" },
    ]);
  });

  it("a compaction shows its row, and why it could not make room when it could not", () => {
    seq = 0;
    const notice = "Compaction could only bring this chat down to 52 000 tokens.";
    const t = apply(startTurn(emptyTranscript(), "q"), [
      ev("context_compacted", { tokens_before: 64000, tokens_after: 30000, summarized: true }),
      ev("context_compacted", { tokens_before: 68000, tokens_after: 52000, summarized: true, notice }),
    ]);
    expect(t.items.slice(1)).toMatchObject([
      { kind: "compacted", before: 64000, after: 30000, summarized: true },
      { kind: "compacted", before: 68000, after: 52000, summarized: true },
      { kind: "notice", tone: "muted", text: notice },
    ]);
    expect(t.items).toHaveLength(4);
  });

  it("an interrupt stops the running rows", () => {
    seq = 0;
    const t = apply(startTurn(emptyTranscript(), "q"), [
      ev("tool_started", { id: "t1", name: "terminal", summary: "sleep 60" }),
      ev("interrupted"),
    ]);
    expect(t.running).toBe(false);
    expect(t.items[1]).toMatchObject({ tools: [{ status: "stopped" }] });
    expect(t.items[2]).toMatchObject({ kind: "notice", text: "Interrupted." });
  });
});

describe("approvals", () => {
  function waiting(): Transcript {
    seq = 0;
    return apply(startTurn(emptyTranscript(), "delete it"), [
      ev("tool_started", { id: "t1", name: "terminal", summary: "rm -rf junk" }),
      ev("approval_needed", { id: "t1", name: "terminal", summary: "rm -rf junk", reason: "deletes files" }),
    ]);
  }

  it("a pending approval waits for a button", () => {
    const t = waiting();
    expect(pendingApprovals(t)).toMatchObject([
      { id: "t1", status: "waiting", approval: { reason: "deletes files", state: "pending" } },
    ]);
  });

  it("approve runs the tool and the row ends ok", () => {
    let t = answerApproval(waiting(), "t1", true);
    expect(pendingApprovals(t)).toEqual([]);
    expect(t.items[1]).toMatchObject({ tools: [{ status: "running", approval: { state: "approved" } }] });
    t = applyEvent(t, ev("tool_finished", { id: "t1", is_error: false, seconds: 0.1, preview: "" }));
    expect(t.items[1]).toMatchObject({ tools: [{ status: "ok", approval: { state: "approved" } }] });
  });

  it("deny ends the row as denied, even though the tool reports an error", () => {
    let t = answerApproval(waiting(), "t1", false);
    t = applyEvent(t, ev("tool_finished", { id: "t1", is_error: true, seconds: 0, preview: "The user denied" }));
    expect(t.items[1]).toMatchObject({ tools: [{ status: "denied", approval: { state: "denied" } }] });
  });

  it("a failed answer can be given again", () => {
    const t = approvalFailed(answerApproval(waiting(), "t1", true), "t1");
    expect(pendingApprovals(t)).toHaveLength(1);
  });
});

describe("stored sessions", () => {
  const messages: StoredMessage[] = [
    { role: "user", content: [{ type: "text", text: "Read /etc/hostname" }] },
    {
      role: "assistant",
      content: [
        { type: "thinking", text: "" },
        { type: "tool_use", id: "a", name: "read_file", input: { path: "/etc/hostname" }, summary: "/etc/hostname" },
        { type: "tool_use", id: "b", name: "terminal", input: { command: "rm x" }, summary: "rm x" },
      ],
    },
    {
      role: "user",
      content: [
        { type: "tool_result", tool_use_id: "a", content: "     1\thomebox" },
        { type: "tool_result", tool_use_id: "b", content: "The user denied this action.", is_error: true },
      ],
    },
    { role: "assistant", content: [{ type: "text", text: "It says `homebox`." }] },
    { role: "user", content: [{ type: "text", text: `${SUMMARY_PREFIX}We talked.` }] },
  ];

  it("shows memories recall added to a message as a recall row, not as the user's words", () => {
    const t = fromMessages([
      {
        role: "user",
        content: [
          { type: "text", text: "When does the backup run?" },
          {
            type: "text",
            text: "[Memories from earlier sessions that may be relevant. ...]\n- Backup runs at 03:00. (2026-11-26)\n- It keeps 14 snapshots.",
          },
        ],
      },
      { role: "assistant", content: [{ type: "text", text: "At 03:00." }] },
    ]);
    expect(t.items.map((i) => i.kind)).toEqual(["user", "recall", "text"]);
    expect(t.items[0]).toMatchObject({ text: "When does the backup run?" });
    expect(t.items[1]).toMatchObject({ results: 2, outcome: "ok", ms: -1 });
  });

  it("draws the same rows as a live turn", () => {
    const t = fromMessages(messages);
    expect(t.items.map((i) => i.kind)).toEqual(["user", "tools", "text", "summary"]);
    expect(t.items[1]).toMatchObject({
      tools: [
        { name: "read_file", summary: "/etc/hostname", status: "ok", preview: "homebox" },
        { name: "terminal", status: "denied" },
      ],
    });
    expect(t.items[3]).toMatchObject({ text: "We talked." });
    expect(toolCounts(t)).toEqual([
      ["read_file", 1],
      ["terminal", 1],
    ]);
  });

  it("cuts at the running turn's prompt so a replay does not draw it twice", () => {
    const running: StoredMessage[] = [
      ...messages.slice(0, 4),
      { role: "user", content: [{ type: "text", text: "next" }] },
      { role: "assistant", content: [{ type: "tool_use", id: "c", name: "terminal", input: {} }] },
      { role: "user", content: [{ type: "tool_result", tool_use_id: "c", content: "" }] },
    ];
    const kept = beforeRunningTurn(running);
    expect(kept).toHaveLength(5);
    expect(kept[4].content).toEqual([{ type: "text", text: "next" }]);
  });
});

describe("following a turn", () => {
  async function* from(events: WireEvent[], fail?: Error) {
    for (const event of events) yield event;
    if (fail) throw fail;
  }

  it("attaches again from the last event when the stream drops", async () => {
    seq = 0;
    const seen: WireEvent[] = [];
    const attached: number[] = [];
    const e1 = ev("text_delta", { text: "a" });
    const e2 = ev("text_delta", { text: "b" });
    const e3 = ev("stream_end");
    let reconnecting = 0;
    let reconnected = 0;
    const end = await followTurn(from([e1, e2], new TypeError("network error")), {
      attach: (after) => {
        attached.push(after);
        return attached.length === 1 ? from([], new TypeError("still down")) : from([e3]);
      },
      onEvent: (e) => seen.push(e),
      onReconnecting: () => (reconnecting += 1),
      onReconnected: () => (reconnected += 1),
      sleep: async () => {},
    });
    expect(end).toBe("done");
    expect(attached).toEqual([2, 2]);
    expect(seen.map((e) => e.seq)).toEqual([1, 2, 3]);
    expect([reconnecting, reconnected]).toEqual([2, 1]);
  });

  it("a stream that just ends early counts as a drop", async () => {
    seq = 0;
    const attached: number[] = [];
    const end = await followTurn(from([ev("text_delta", { text: "a" })]), {
      attach: (after) => {
        attached.push(after);
        return from([ev("interrupted")]);
      },
      onEvent: () => {},
      sleep: async () => {},
    });
    expect(end).toBe("interrupted");
    expect(attached).toEqual([1]);
  });

  it("does not attach to an older turn when the new one never started", async () => {
    await expect(
      followTurn(from([], new ApiError("http", "a turn is already running", 409)), {
        attach: () => {
          throw new Error("must not attach");
        },
        onEvent: () => {},
      }),
    ).rejects.toMatchObject({ status: 409 });
  });

  it("gives up when the daemon no longer has the turn", async () => {
    seq = 0;
    const end = await followTurn(from([ev("text_delta", { text: "a" })], new TypeError("x")), {
      attach: () => from([], new ApiError("http", "no turn to attach to", 404)),
      onEvent: () => {},
      sleep: async () => {},
    });
    expect(end).toBe("lost");
  });

  it("stops quietly when the view goes away", async () => {
    seq = 0;
    const controller = new AbortController();
    const end = await followTurn(from([ev("text_delta", { text: "a" })], new TypeError("x")), {
      attach: () => from([]),
      onEvent: () => controller.abort(),
      signal: controller.signal,
      sleep: async () => {},
    });
    expect(end).toBe("aborted");
  });
});

describe("a run of tool calls as one group", () => {
  const row = (name: string, status: ToolRow["status"] = "ok", extra: Partial<ToolRow> = {}): ToolRow => ({
    id: `${name}-${Math.random()}`,
    name,
    summary: "",
    status,
    ...extra,
  });

  it("says what the run did in plain words", () => {
    expect(
      groupSummary([row("terminal"), row("read_file"), row("terminal"), row("read_file"), row("terminal")]),
    ).toBe("Ran 3 commands, read 2 files");
    expect(groupSummary([row("patch_file"), row("web_search"), row("mcp_call"), row("weird_tool")])).toBe(
      "Edited 1 file, searched the web once, called 1 MCP tool, used 1 tool",
    );
    expect(groupSummary([row("read_file"), row("write_file"), row("learn")])).toBe(
      "Read 1 file, wrote 1 file, saved 1 lesson",
    );
  });

  it("says what runs right now while the group is live", () => {
    expect(groupDoing([row("read_file"), row("terminal", "running")])).toBe("running");
    expect(groupDoing([row("terminal", "waiting")])).toBe("waiting for approval");
    expect(groupDoing([row("terminal")])).toBeNull();
  });

  it("folds to nothing but what must stay visible", () => {
    const rows = [row("terminal"), row("read_file", "error"), row("terminal", "denied"), row("terminal")];
    expect(visibleRows(rows, false).map((r) => r.status)).toEqual(["error", "denied"]);
    expect(visibleRows(rows, true)).toHaveLength(4);
    const waiting = row("terminal", "waiting", { approval: { reason: "rm -rf", state: "pending" } });
    expect(visibleRows([row("terminal"), waiting], false)).toEqual([waiting]);
    expect(visibleRows([row("terminal"), row("terminal", "running")], false).map((r) => r.status)).toEqual([
      "running",
    ]);
  });

  it("leaves a single call as a plain row", () => {
    const one = [row("terminal")];
    expect(visibleRows(one, false)).toEqual(one);
    expect(GROUP_FROM).toBe(2);
  });

  it("groups consecutive calls of a live turn, and text between them starts a new group", () => {
    let t = startTurn(emptyTranscript(), "go");
    t = applyEvent(t, { type: "tool_started", seq: 1, id: "a", name: "terminal", summary: "ls" });
    t = applyEvent(t, { type: "tool_finished", seq: 2, id: "a", seconds: 0.1 });
    t = applyEvent(t, { type: "tool_started", seq: 3, id: "b", name: "read_file", summary: "x" });
    t = applyEvent(t, { type: "tool_finished", seq: 4, id: "b", seconds: 0.1 });
    t = applyEvent(t, { type: "text_delta", seq: 5, text: "Now the next part." });
    t = applyEvent(t, { type: "tool_started", seq: 6, id: "c", name: "terminal", summary: "pwd" });
    const groups = t.items.filter((i) => i.kind === "tools");
    expect(groups.map((g) => (g.kind === "tools" ? g.tools.length : 0))).toEqual([2, 1]);
  });

  it("groups the calls of a stored turn across model steps", () => {
    const t = fromMessages([
      { role: "user", content: "go" },
      { role: "assistant", content: [{ type: "tool_use", id: "1", name: "terminal", summary: "ls" }] },
      { role: "user", content: [{ type: "tool_result", tool_use_id: "1", content: "a" }] },
      { role: "assistant", content: [{ type: "tool_use", id: "2", name: "read_file", summary: "a" }] },
      { role: "user", content: [{ type: "tool_result", tool_use_id: "2", content: "boom", is_error: true }] },
      { role: "assistant", content: [{ type: "text", text: "Done." }] },
    ]);
    const group = t.items.find((i) => i.kind === "tools");
    expect(group?.kind === "tools" && groupSummary(group.tools)).toBe("Ran 1 command, read 1 file");
    expect(group?.kind === "tools" && visibleRows(group.tools, false).map((r) => r.id)).toEqual(["2"]);
  });
});

describe("the harness's first round", () => {
  it("shows one retry row that counts up, then which model answered", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "hi");
    t = apply(t, [
      ev("retrying", { seconds: 2, attempt: 1, attempts: 3, model: "claude/claude-haiku-5-5", reason: "529" }),
      ev("retrying", { seconds: 5, attempt: 2, attempts: 3, model: "claude/claude-haiku-5-5", reason: "529" }),
      ev("model_fallback", { model: "claude/claude-haiku-5-5", fallback: "claude/claude-sonnet-5-5", reason: "529" }),
      ev("text_delta", { text: "Hello." }),
    ]);
    const kinds = t.items.map((i) => i.kind);
    expect(kinds).toEqual(["user", "retry", "fallback", "text"]);
    const retry = t.items[1];
    expect(retry.kind === "retry" && retry.attempt).toBe(2);
    expect(retry.kind === "retry" && retry.done).toBe(true); // the turn went on
    expect(answeredBy(t.items)).toBe("claude/claude-sonnet-5-5");
  });

  it("keeps rows of parallel calls apart when they finish out of order", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "read three");
    t = apply(t, [
      ev("tool_started", { id: "a", name: "read_file", summary: "a.py" }),
      ev("tool_started", { id: "b", name: "read_file", summary: "b.py" }),
      ev("tool_started", { id: "c", name: "read_file", summary: "c.py" }),
      ev("tool_finished", { id: "c", name: "read_file", is_error: false, seconds: 0.1, preview: "C" }),
      ev("tool_finished", { id: "a", name: "read_file", is_error: true, seconds: 0.3, preview: "no file" }),
    ]);
    const group = t.items.find((i) => i.kind === "tools");
    expect(group?.kind === "tools" && group.tools.map((r) => [r.summary, r.status])).toEqual([
      ["a.py", "error"],
      ["b.py", "running"],
      ["c.py", "ok"],
    ]);
  });

  it("draws the task list as one checklist per turn, live and from storage", () => {
    seq = 0;
    const first = [
      { content: "Read", status: "in_progress" },
      { content: "Fix", status: "pending" },
    ];
    const second = [
      { content: "Read", status: "completed" },
      { content: "Fix", status: "in_progress" },
    ];
    let t = startTurn(emptyTranscript(), "fix it");
    t = apply(t, [
      ev("project_context", { files: ["~/p/AGENTS.md"], where: "system" }),
      ev("tool_started", { id: "t1", name: "todo", summary: "0 of 2 done" }),
      ev("todo_updated", { items: first }),
      ev("tool_finished", { id: "t1", name: "todo", is_error: false, seconds: 0, preview: "" }),
      ev("tool_started", { id: "r1", name: "read_file", summary: "a.py" }),
      ev("tool_finished", { id: "r1", name: "read_file", is_error: false, seconds: 0, preview: "" }),
      ev("todo_updated", { items: second }),
    ]);
    expect(t.items.map((i) => i.kind)).toEqual(["user", "project", "todo", "tools"]);
    const todo = t.items[2];
    expect(todo.kind === "todo" && todo.items).toEqual(second);

    const stored: StoredMessage[] = [
      { role: "user", content: [{ type: "text", text: "fix it" }] },
      {
        role: "assistant",
        content: [{ type: "tool_use", id: "t1", name: "todo", input: { todos: first } }],
      },
      { role: "user", content: [{ type: "tool_result", tool_use_id: "t1", content: "saved" }] },
      {
        role: "assistant",
        content: [{ type: "tool_use", id: "t2", name: "todo", input: { todos: second } }],
      },
    ];
    const loaded = fromMessages(stored);
    expect(loaded.items.map((i) => i.kind)).toEqual(["user", "todo"]);
    const again = loaded.items[1];
    expect(again.kind === "todo" && again.items).toEqual(second);
  });
});

describe("the trust check in the transcript", () => {
  it("a checked call carries the owner's words, and an ask carries the check's reason", async () => {
    const { applyEvent, startTurn, emptyTranscript, trustTooltip } = await import("./transcript");
    let t = startTurn(emptyTranscript(), "email Anna");
    t = applyEvent(t, { seq: 1, type: "tool_started", id: "c1", name: "mcp_call", summary: "mail/send {}" });
    t = applyEvent(t, {
      seq: 2,
      type: "tool_finished",
      id: "c1",
      name: "mcp_call",
      is_error: false,
      seconds: 0.3,
      preview: "Sent.",
      trust: { decision: "allow", quotes: [{ message_id: 4, quote: "email Anna" }], ms: 812 },
    });
    t = applyEvent(t, { seq: 3, type: "tool_started", id: "c2", name: "mcp_call", summary: "mail/send {}" });
    t = applyEvent(t, {
      seq: 4,
      type: "approval_needed",
      id: "c2",
      name: "mcp_call",
      summary: "mail/send {}",
      reason: "You didn't name this recipient",
      trust_reason: "You didn't name this recipient",
    });
    const rows = t.items.flatMap((item) => (item.kind === "tools" ? item.tools : []));
    expect(rows[0].trust?.quotes[0].quote).toBe("email Anna");
    expect(trustTooltip(rows[0].trust!)).toBe("Because you said: 'email Anna'");
    expect(rows[1].approval?.trustReason).toBe("You didn't name this recipient");
    expect(rows[1].trust).toBeUndefined();
  });

  it("an ask or a malformed note never shows as checked", async () => {
    const { trustNote } = await import("./transcript");
    expect(trustNote({ decision: "ask", quotes: [] })).toBeUndefined();
    expect(trustNote("allow")).toBeUndefined();
    expect(trustNote({ decision: "allow", quotes: [{ quote: "" }, 3] })?.quotes).toEqual([]);
  });
});

describe("a job's run in its chat", () => {
  it("is one row with what it was given, not words he wrote", () => {
    const messages: StoredMessage[] = [
      {
        id: 1,
        role: "user",
        content: [
          { type: "text", text: `${JOB_PREFIX}aksjeresearch · gate run · 2026-11-30 17:00 UTC` },
          { type: "text", text: "[You are running as the scheduled Gary job ...]" },
          { type: "text", text: "## Script Output\nnews" },
          { type: "text", text: "Vurder saken" },
        ],
      } as unknown as StoredMessage,
      { id: 2, role: "assistant", content: [{ type: "text", text: "En idé." }] } as unknown as StoredMessage,
      { id: 3, role: "user", content: [{ type: "text", text: "Fortell mer" }] } as unknown as StoredMessage,
    ];
    const t = fromMessages(messages);
    expect(t.items.map((item) => item.kind)).toEqual(["job", "text", "user"]);
    const job = t.items[0] as Extract<(typeof t.items)[number], { kind: "job" }>;
    expect(job.line).toBe("aksjeresearch · gate run · 2026-11-30 17:00 UTC");
    expect(job.detail).toContain("## Script Output") ;
    expect(job.detail.endsWith("Vurder saken")).toBe(true);
  });
});

describe("files Gary sent (send_file)", () => {
  const png = { type: "attachment", id: "a".repeat(16), name: "banner.png", media_type: "image/png", size: 10, kind: "image" };
  it("draws them after the call, live and from history", () => {
    let t = emptyTranscript();
    t = applyEvent(t, { type: "tool_started", seq: 1, id: "c1", name: "send_file", summary: "banner.png" });
    t = applyEvent(t, { type: "tool_finished", seq: 2, id: "c1", name: "send_file", is_error: false, seconds: 0.1, preview: "Sent", sent: [png] });
    expect(t.items.at(-1)).toMatchObject({ kind: "sent", files: [{ name: "banner.png" }] });
    const stored = fromMessages([
      { role: "user", content: [{ type: "text", text: "send it" }] },
      { role: "assistant", content: [{ type: "tool_use", id: "c1", name: "send_file", input: { path: "banner.png" } }] },
      { role: "user", content: [{ type: "tool_result", tool_use_id: "c1", content: [{ type: "text", text: "Sent" }, png] }] },
    ] as never);
    expect(stored.items.some((item) => item.kind === "sent")).toBe(true);
  });
});

describe("review after build", () => {
  const blocker = { severity: "blocker", file: "calc.py", line: 3, problem: "add() subtracts", fix: "use +" };
  const nit = { severity: "nit", file: "calc.py", line: 0, problem: "no docstring", fix: "" };

  it("draws a checking card live, then its verdict and findings, then the fix turn's words", () => {
    let t = startTurn(emptyTranscript(), "add an add function");
    t = apply(t, [
      ev("text_delta", { text: "Done." }),
      ev("review_started", { round: 1, files: ["calc.py"] }),
    ]);
    expect(t.items.at(-1)).toMatchObject({ kind: "review", round: 1, verdict: "checking", files: ["calc.py"] });
    t = apply(t, [ev("review_finished", { round: 1, verdict: "fix", findings: [blocker, nit], error: "", fixing: true })]);
    const card = t.items.filter((i) => i.kind === "review");
    expect(card).toHaveLength(1);
    expect(card[0]).toMatchObject({ verdict: "fix", fixing: true, files: ["calc.py"] });
    t = apply(t, [
      ev("text_delta", { text: "Fixed add()." }),
      ev("review_started", { round: 2, files: ["calc.py"] }),
      ev("review_finished", { round: 2, verdict: "pass", findings: [], error: "", fixing: false }),
      ev("turn_done", { stop_reason: "end_turn" }),
      ev("stream_end"),
    ]);
    expect(t.items.map((i) => i.kind)).toEqual(["user", "text", "review", "text", "review"]);
    expect(t.items.at(-1)).toMatchObject({ round: 2, verdict: "pass" });
  });

  it("a stopped turn leaves the card stopped, and a failed review shows its error", () => {
    let t = startTurn(emptyTranscript(), "x");
    t = apply(t, [ev("review_started", { round: 1, files: ["a.py", "b.py"] }), ev("interrupted")]);
    expect(t.items.find((i) => i.kind === "review")).toMatchObject({ verdict: "stopped" });
    t = apply(t, [ev("review_finished", { round: 1, verdict: "error", findings: [], error: "The review took too long." })]);
    expect(t.items.at(-1)).toMatchObject({ kind: "review", verdict: "error", error: "The review took too long." });
  });

  it("draws the same cards from history, and the fix message is not the owner's words", () => {
    const stored: StoredMessage[] = [
      { role: "user", content: [{ type: "text", text: "add an add function" }] },
      {
        role: "assistant",
        content: [{ type: "text", text: "Done." }],
        meta: { reviews: [{ round: 1, verdict: "fix", findings: [blocker, nit], error: "", files: ["calc.py"], fixing: true }] },
      },
      {
        role: "user",
        content: [{ type: "text", text: "[Review] An independent reviewer checked your change (round 1) and found:" }],
        meta: { auto: "review", round: 1, findings: 1 },
      },
      {
        role: "assistant",
        content: [{ type: "text", text: "Fixed add()." }],
        meta: { reviews: [{ round: 2, verdict: "pass", findings: [], error: "", files: ["calc.py"], fixing: false }] },
      },
    ];
    const t = fromMessages(stored);
    expect(t.items.map((i) => i.kind)).toEqual(["user", "text", "review", "text", "review"]);
    expect(t.items.filter((i) => i.kind === "user")).toHaveLength(1);
    expect(t.items[2]).toMatchObject({ round: 1, verdict: "fix", fixing: true, files: ["calc.py"] });
    expect(t.items[2].kind === "review" && t.items[2].findings).toHaveLength(2);
    // joining the turn while it fixes: the replay starts at the owner's message, not Gary's
    expect(beforeRunningTurn(stored)).toHaveLength(1);
  });

  it("groups findings by severity, blockers first, with file:line", () => {
    expect(findingGroups([nit, blocker]).map((g) => g.severity)).toEqual(["blocker", "nit"]);
    expect(findingPlace(blocker)).toBe("calc.py:3");
    expect(findingPlace(nit)).toBe("calc.py");
    expect(findingPlace({ ...nit, file: "" })).toBe("");
  });
});

describe("next steps as buttons", () => {
  const gate = { label: "Run the quality gate", prompt: "the calc module", action: "quality_gate" };
  const deploy = { label: "Deploy", prompt: "deploy it", action: "" };

  it("come live at the end of the turn, and go when a new message is sent", () => {
    let t = startTurn(emptyTranscript(), "fix it");
    t = apply(t, [
      ev("text_delta", { text: "Fixed." }),
      ev("suggestions", { steps: [gate, deploy, { label: "", prompt: "no label" }] }),
      ev("turn_done", { stop_reason: "end_turn" }),
      ev("stream_end"),
    ]);
    expect(t.items.at(-1)).toMatchObject({ kind: "steps", steps: [gate, deploy] });
    t = startTurn(t, "Run the quality gate");
    expect(t.items.some((i) => i.kind === "steps")).toBe(false);
    expect(t.items.at(-1)).toMatchObject({ kind: "user", text: "Run the quality gate" });
  });

  it("from history: only under the last answer, and a tapped step shows its label", () => {
    const older: StoredMessage = {
      role: "assistant",
      content: [{ type: "text", text: "Fixed." }],
      meta: { suggestions: [gate] },
    };
    const tapped: StoredMessage = {
      role: "user",
      content: [{ type: "text", text: "Run the quality gate on what was just changed..." }],
      meta: { label: "Run the quality gate" },
    };
    const answer: StoredMessage = {
      role: "assistant",
      content: [{ type: "text", text: "All gates pass." }],
      meta: { suggestions: [deploy] },
    };
    const t = fromMessages([{ role: "user", content: "fix it" }, older, tapped, answer]);
    const steps = t.items.filter((i) => i.kind === "steps");
    expect(steps).toHaveLength(1);
    expect(t.items.at(-1)).toMatchObject({ kind: "steps", steps: [deploy] });
    expect(t.items.filter((i) => i.kind === "user").map((i) => i.kind === "user" && i.text)).toEqual([
      "fix it",
      "Run the quality gate",
    ]);
    // without the step buttons' meta (an older Gary) nothing extra is drawn
    expect(fromMessages([{ role: "assistant", content: "hi" }]).items.map((i) => i.kind)).toEqual(["text"]);
  });
});

describe("a skill loaded with /name", () => {
  it("shows which skill was used, live and from history", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "/graphify notatene");
    t = applyEvent(t, ev("skill_loaded", { name: "graphify" }));
    expect(t.items.map((i) => i.kind)).toEqual(["user", "skill"]);
    expect(t.items[1]).toMatchObject({ kind: "skill", name: "graphify", action: "loaded" });

    const stored = fromMessages([
      {
        role: "user",
        content: [
          { type: "text", text: '[The owner typed /graphify: the skill "graphify" is loaded. …]' },
          { type: "text", text: "/graphify notatene" },
        ],
        meta: { label: "/graphify notatene", skills: ["graphify"] },
      },
    ] as StoredMessage[]);
    // the words typed, never the skill's text; then the same row
    expect(stored.items[0]).toMatchObject({ kind: "user", text: "/graphify notatene" });
    expect(stored.items[1]).toMatchObject({ kind: "skill", name: "graphify", action: "loaded" });
  });
});

describe("a turn stopped for going in circles (no progress)", () => {
  // what the daemon sends and stores (tests/test_progress.py): the same turn_error and stored
  // notice as the step limit, and the notes to the model in tool-result messages marked auto
  const notice =
    'Stopped: no progress. The last tool calls only brought back what had already been seen in this turn, even after the model was told. Say "continue" to go on.';
  const report = "The web service fails at start: port 8080 is already in use.";
  const call = (id: string): StoredMessage => ({
    role: "assistant",
    content: [
      { type: "text", text: "Reading the log." },
      { type: "tool_use", id, name: "terminal", input: { command: "journalctl -u web" }, summary: "journalctl -u web" },
    ],
  });
  const result = (id: string, note?: string): StoredMessage => ({
    role: "user",
    content: [
      { type: "tool_result", tool_use_id: id, content: "Dec 15 10:42:11 box web[4107]: error: listen tcp :8080" },
      ...(note ? [{ type: "text" as const, text: note }] : []),
    ],
    ...(note ? { meta: { auto: "progress" } } : {}),
  });
  const stored: StoredMessage[] = [
    { role: "user", content: [{ type: "text", text: "Make it listen on 8081." }] },
    call("a"),
    result("a"),
    call("b"),
    result("b", "[Gary: no progress] 3 of your recent tool calls returned nothing new."),
    call("c"),
    result("c", "[Gary: stopped] Your tool calls kept returning what you had already seen."),
    {
      role: "assistant",
      content: [
        { type: "text", text: report },
        { type: "text", text: notice },
      ],
      meta: { model: "fake/fake-1" },
    },
  ];

  it("live: what was found streams, then the reason as an error notice", () => {
    seq = 0;
    const t = apply(startTurn(emptyTranscript(), "Make it listen on 8081."), [
      ev("tool_started", { id: "c", name: "terminal", summary: "journalctl -u web" }),
      ev("tool_finished", { id: "c", name: "terminal", is_error: false, seconds: 0.1, preview: "Dec 15" }),
      ev("text_delta", { text: report }),
      ev("turn_error", { message: notice }),
      ev("stream_end"),
    ]);
    expect(t.items.slice(-2)).toMatchObject([
      { kind: "text", text: report },
      { kind: "notice", tone: "error", text: notice },
    ]);
    expect(t.running).toBe(false);
  });

  it("reopened: the notes to the model stay hidden, the results, the report and the reason show", () => {
    const t = fromMessages(stored);
    expect(t.items.filter((i) => i.kind === "user")).toHaveLength(1);
    const words = JSON.stringify(t.items);
    expect(words).not.toContain("[Gary: no progress]");
    expect(words).not.toContain("[Gary: stopped]");
    expect(t.items.at(-1)).toMatchObject({ kind: "text", text: `${report}\n\n${notice}` });
    const rows = t.items.flatMap((i) => (i.kind === "tools" ? i.tools : []));
    expect(rows.map((r) => r.status)).toEqual(["ok", "ok", "ok"]);
  });

  it("the next turn starts after the stop, not inside it", () => {
    const next: StoredMessage[] = [...stored, { role: "user", content: [{ type: "text", text: "continue" }] }];
    expect(beforeRunningTurn(next)).toEqual(next);
    // and while the stopped turn itself is replayed, it starts at the owner's message
    expect(beforeRunningTurn(stored)).toHaveLength(1);
  });
});

describe("Auto: a hand-over, the owner's overrule and asking again", () => {
  const FAST = "claude/claude-haiku-5-5";
  const SMART = "claude/claude-opus-5-5";
  const handedOver = (): WireEvent[] => [
    ev("auto", { route: "fast", reason: "auto", fast: FAST, smart: SMART }),
    ev("step_started", { model: FAST }),
    ev("tool_started", { id: "h1", name: "hand_over", summary: "a proof with a catch" }),
    ev("tool_finished", { id: "h1", name: "hand_over", is_error: false, seconds: 0, preview: "Handed over." }),
    ev("handed_over", { fast: FAST, smart: SMART, reason: "a proof with a catch" }),
    ev("step_started", { model: SMART }),
    ev("text_delta", { text: "Proven." }),
  ];

  it("is one line and not a tool row, and the smart model's words are stamped with it", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "a puzzle");
    t = apply(t, handedOver().slice(0, 3));
    const handing = t.items.find((i) => i.kind === "handover");
    expect(handing).toMatchObject({ state: "handing", smart: SMART, reason: "a proof with a catch" });
    t = apply(t, handedOver().slice(3));
    expect(t.items.filter((i) => i.kind === "tools")).toHaveLength(0);
    expect(t.items.find((i) => i.kind === "handover")).toMatchObject({ state: "done", smart: SMART });
    const text = t.items.find((i) => i.kind === "text")!;
    expect(t.models[text.key]).toBe(SMART);
    expect(t.auto).toEqual({ fast: FAST, smart: SMART });
  });

  it("keeps the fast model's tool rows from before the hand-over", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "look and think");
    t = apply(t, [
      ev("step_started", { model: FAST }),
      ev("tool_started", { id: "t1", name: "terminal", summary: "ls" }),
      ev("tool_finished", { id: "t1", name: "terminal", is_error: false, seconds: 0.1, preview: "a" }),
      ev("tool_started", { id: "h1", name: "hand_over", summary: "hard" }),
      ev("tool_finished", { id: "h1", name: "hand_over", is_error: false, preview: "Handed over." }),
      ev("handed_over", { fast: FAST, smart: SMART, reason: "hard" }),
    ]);
    expect(t.items.map((i) => i.kind)).toEqual(["user", "tools", "handover"]);
  });

  it("takes the line away when the hand-over is refused (the owner kept it fast)", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "a hard riddle", [], "fast");
    t = apply(t, [
      ev("tool_started", { id: "h1", name: "hand_over", summary: "" }),
      ev("tool_finished", { id: "h1", name: "hand_over", is_error: true, preview: "Not handed over: the person asked" }),
    ]);
    expect(t.items.map((i) => i.kind)).toEqual(["user"]);
    expect(t.items[0]).toMatchObject({ route: "fast" });
  });

  it("says why a turn went straight to the smart model only for a reason the owner did not give", () => {
    seq = 0;
    let t = apply(startTurn(emptyTranscript(), "x"), [ev("auto", { route: "smart", reason: "owner", fast: FAST, smart: SMART })]);
    expect(t.items.some((i) => i.kind === "routed")).toBe(false);
    t = apply(startTurn(emptyTranscript(), "x"), [ev("auto", { route: "smart", reason: "long", fast: FAST, smart: SMART })]);
    expect(t.items.find((i) => i.kind === "routed")).toMatchObject({ reason: "long", smart: SMART });
  });

  it("starts an 'ask again' turn as a row of Gary's, and forgets the last turn's models", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "hi");
    t = apply(t, [ev("auto", { route: "fast", reason: "auto", fast: FAST, smart: SMART })]);
    t = startTurn(t, "Ask the smart model instead", [], "again");
    expect(t.items[t.items.length - 1]).toMatchObject({ kind: "user", again: true, text: "Ask the smart model instead" });
    expect(t.auto).toBeNull();
  });

  it("is drawn from history the same way: the line, the marks and the row", () => {
    const messages: StoredMessage[] = [
      { role: "user", content: [{ type: "text", text: "explain" }], meta: { route: "smart" } },
      {
        role: "assistant",
        content: [{ type: "tool_use", id: "h1", name: "hand_over", input: { reason: "r" }, summary: "a proof" }],
        meta: { model: FAST },
      },
      { role: "user", content: [{ type: "tool_result", tool_use_id: "h1", content: "Handed over. The smart model answers this message now." }] },
      { role: "assistant", content: [{ type: "text", text: "Proven." }], meta: { model: SMART } },
      { role: "user", content: [{ type: "text", text: "Answer my last message again." }], meta: { label: "Ask the smart model instead", route: "smart", again: true } },
      { role: "assistant", content: [{ type: "text", text: "Again." }], meta: { model: SMART } },
    ];
    const t = fromMessages(messages);
    expect(t.items.map((i) => i.kind)).toEqual(["user", "handover", "text", "user", "text"]);
    expect(t.items[0]).toMatchObject({ route: "smart", text: "explain" });
    expect(t.items[1]).toMatchObject({ state: "done", reason: "a proof", smart: SMART });
    expect(t.items[3]).toMatchObject({ again: true, text: "Ask the smart model instead" });
  });

  it("draws no line for a hand-over from history that was refused", () => {
    const t = fromMessages([
      { role: "user", content: [{ type: "text", text: "hard" }], meta: { route: "fast" } },
      { role: "assistant", content: [{ type: "tool_use", id: "h1", name: "hand_over", input: { reason: "r" }, summary: "" }], meta: { model: FAST } },
      { role: "user", content: [{ type: "tool_result", tool_use_id: "h1", content: "Not handed over: the person asked that you answer this message yourself.", is_error: true }] },
      { role: "assistant", content: [{ type: "text", text: "Done." }], meta: { model: FAST } },
    ]);
    expect(t.items.map((i) => i.kind)).toEqual(["user", "text"]);
  });

  it("heads a handed-over answer with the model that wrote it, and a fast one with its own", () => {
    seq = 0;
    let t = startTurn(emptyTranscript(), "a puzzle");
    t = apply(t, handedOver());
    const items = t.items.filter((i) => i.kind !== "user");
    expect(autoAnswerModels(t, items, true)).toEqual({ model: SMART, by: null });
    // outside Auto the same items keep the old rule (first writer, then "answered by")
    expect(autoAnswerModels(t, items, false)).toEqual(answerModels(t, items));
  });
});
