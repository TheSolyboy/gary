/** Home: ask Gary, see what runs, recent sessions, usage and status. Every number is real. */

import { Fragment, useLayoutEffect, useMemo, useRef, useState } from "react";
import { HomeMemory } from "../components/HomeMemory";
import { Icon, Spinner } from "../components/Icons";
import { Quiff } from "../components/Quiff";
import type { QuiffState } from "../lib/quiff";
import { AgentPicker, ModelPicker } from "../components/Pickers";
import { TopBar, uptime } from "../components/Shell";
import type { Job, PlanWindow, SessionSummary } from "../lib/api";
import { handOff, openSettings, useGary, type Route } from "../lib/context";
import { GARY, useAgents } from "../lib/agents";
import type { Agent } from "../lib/api";
import { autoGrow, useCached } from "../lib/hooks";
import { cacheKey } from "../lib/cache";
import {
  LEVEL_COLOURS,
  cellDate,
  labelledDay,
  monthGrid,
  stripLayout,
  type MonthCell,
} from "../lib/usageMonth";
import {
  ago,
  compactNumber,
  duration,
  greeting,
  homePath,
  isJobSession,
  modelLabel,
  resetsIn,
  sessionTitle,
  until,
} from "../lib/strings";

type Filter = "all" | "chats" | "jobs";

const CHECK_SERVER =
  "Check this machine: free RAM, disk use per mount and the busiest processes. Short answer.";

export function Home({ go }: { go: (r: Route) => void }) {
  const { client, status, version, touch, health } = useGary();
  const agents = useAgents(client, health.api ?? 1);
  const [agentId, setAgentId] = useState("gary");
  const agent = agents.find((a) => a.id === agentId) ?? agents[0] ?? GARY;
  const [text, setText] = useState("");
  const [model, setModel] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const box = useRef<HTMLTextAreaElement>(null);

  // every card opens with what it showed last time (lib/cache.ts) and refreshes behind it
  const keep = { persist: true };
  const sessions = useCached(cacheKey(client, "sessions:30"), () => client.sessions(30), [client, version], 10_000, keep);
  // 31 days: enough for the whole month from a daemon that does not send `month_daily` (API < 12)
  const usage = useCached(cacheKey(client, "usage:31"), () => client.usage(31), [client, version], 60_000, keep);
  const jobs = useCached(cacheKey(client, "jobs"), () => client.jobs(), [client, version], 30_000, keep);
  const memory = useCached(
    status?.memory ? cacheKey(client, "memory:stats:") : null,
    () => (status?.memory ? client.memoryStats() : Promise.resolve(null)),
    [client, status?.memory, version],
    60_000,
    keep,
  );

  const chosenModel = model ?? (agent.model || status?.model) ?? "";
  const hello = greeting();

  const send = async (prompt: string) => {
    const clean = prompt.trim();
    if (!clean || sending) return;
    setSending(true);
    setError(null);
    try {
      const session = await client.createSession({
        ...(model ? { model } : {}),
        ...(agent.id !== "gary" ? { agent: agent.id } : {}),
      });
      handOff(session.id, { text: clean });
      touch();
      go({ name: "chat", id: session.id });
    } catch (e) {
      setError((e as Error).message);
      setSending(false);
    }
  };

  const all = sessions.data?.sessions ?? [];
  const shown = all
    .filter((s) =>
      filter === "all" ? true : filter === "jobs" ? isJobSession(s.title, s.job) : !isJobSession(s.title, s.job),
    )
    .slice(0, 5);
  const latest = all.find((s) => !isJobSession(s.title, s.job));

  return (
    <>
      <TopBar crumbs={<b>Home</b>} />
      <div className="hscroll">
        <div className="hgrid">
          <section className="center">
            <div className="greet">
              <i />
              {hello.hello}
            </div>
            <h1>
              {hello.headline[0]}
              <br />
              {hello.headline[1]}
            </h1>
            <div className="prompt glass">
              <textarea
                ref={box}
                rows={2}
                value={text}
                placeholder={`Ask ${agent.name}, or give ${agent.id === "gary" ? "him" : "it"} a job …`}
                aria-label={`Ask ${agent.name}`}
                onChange={(e) => {
                  setText(e.target.value);
                  autoGrow(e.target);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    void send(text);
                  }
                }}
              />
              <div className="prow">
                <div className="pchips">
                  <AgentPicker
                    agents={agents.length ? agents : [agent]}
                    agent={agent}
                    up={false}
                    className="pc agent-pill"
                    onPick={(a) => {
                      setAgentId(a.id);
                      setModel(null);
                    }}
                    onManage={() => openSettings(go, "agents")}
                  />
                  {chosenModel && (
                    <ModelPicker model={chosenModel} onPick={setModel} className="pc" up={false} />
                  )}
                  {error && <span className="row-note err">{error}</span>}
                </div>
                <button className="gen" onClick={() => void send(text)} disabled={!text.trim() || sending}>
                  <Icon name="sparkle" small />
                  Send
                </button>
              </div>
            </div>
            <div className="qa">
              <button className="qc glass" onClick={() => void send(CHECK_SERVER)}>
                <div className="qi">
                  <Icon name="server" />
                </div>
                <div>
                  <b>Check server</b>
                  <span>RAM, disk and processes</span>
                </div>
                <Icon name="arrow" small className="mut" />
              </button>
              <button
                className="qc glass"
                onClick={() => go({ name: "chat", id: latest?.id ?? null })}
                disabled={!latest}
              >
                <div className="qi">
                  <Icon name="chat" />
                </div>
                <div>
                  <b>Continue</b>
                  <span>{latest ? sessionTitle(latest.title, latest.id) : "No sessions yet"}</span>
                </div>
                <Icon name="arrow" small className="mut" />
              </button>
              <button className="qc glass" onClick={() => go({ name: "jobs" })}>
                <div className="qi">
                  <Icon name="jobs" />
                </div>
                <div>
                  <b>New job</b>
                  <span>Run something on a schedule</span>
                </div>
                <Icon name="arrow" small className="mut" />
              </button>
            </div>
            <div className="sh">
              <h2>Recent sessions</h2>
              <div className="seg" role="tablist">
                {(["all", "chats", "jobs"] as Filter[]).map((f) => (
                  <button
                    key={f}
                    role="tab"
                    aria-selected={filter === f}
                    className={filter === f ? "on" : ""}
                    onClick={() => setFilter(f)}
                  >
                    {f === "all" ? "All" : f === "chats" ? "Chats" : "Jobs"}
                  </button>
                ))}
              </div>
              <button className="va" onClick={() => go({ name: "chat", id: all[0]?.id ?? null })}>
                Open chat <Icon name="arrow" small />
              </button>
            </div>
            <SessionTable sessions={shown} loading={!sessions.data} go={go} compact />
          </section>
          <section className="rcol">
            <RunningCard sessions={all} jobs={jobs.data?.jobs ?? []} go={go} />
            {usage.data?.plan && usage.data.plan.windows.length > 0 && (
              <PlanCard windows={usage.data.plan.windows} />
            )}
            <UsageCard
              daily={usage.data ? (usage.data.month_daily ?? usage.data.daily) : null}
              month={usage.data?.month?.total_tokens ?? null}
              topModel={
                (usage.data?.month_by_model ?? usage.data?.by_model)?.[0]?.model ?? null
              }
            />
            <StatusCard
              memoryTotal={memory.data?.total ?? null}
              memoryError={memory.error}
              onTalk={(id) => go({ name: "chat", id: null, agent: id })}
            />
          </section>
        </div>
        <HomeMemory stats={memory.data} error={memory.error} go={go} />
      </div>
    </>
  );
}

export function SessionTable({
  sessions,
  loading,
  go,
  compact = false,
}: {
  sessions: SessionSummary[];
  loading: boolean;
  go: (r: Route) => void;
  /** Home's narrow table: title (with the model under it), status and when. */
  compact?: boolean;
}) {
  if (compact) {
    return (
      <div className="tbl glass compact" data-testid="sessions-table">
        <div className="tr th">
          <span>Session</span>
          <span>Status</span>
          <span>Last</span>
        </div>
        {!loading && sessions.length === 0 && <div className="none">No sessions here yet.</div>}
        {sessions.map((s) => {
          const job = isJobSession(s.title, s.job);
          return (
            <button className="tr" key={s.id} onClick={() => go({ name: "chat", id: s.id })}>
              <span className="nm">
                <b>{sessionTitle(s.title, s.id)}</b>
                <em>
                  {modelLabel(s.model)}
                  {" · "}
                  {job ? "Scheduled job" : s.cwd ? homePath(s.cwd) : s.id}
                </em>
              </span>
              <span>
                <StatusChip running={s.running} job={job} />
              </span>
              <span className="mut">{ago(s.updated_at)}</span>
            </button>
          );
        })}
      </div>
    );
  }
  return (
    <div className="tbl glass" data-testid="sessions-table">
      <div className="tr th">
        <span>Session</span>
        <span>Status</span>
        <span>Model</span>
        <span>Length</span>
        <span>Last</span>
      </div>
      {!loading && sessions.length === 0 && <div className="none">No sessions here yet.</div>}
      {sessions.map((s) => {
        const job = isJobSession(s.title, s.job);
        return (
          <button className="tr" key={s.id} onClick={() => go({ name: "chat", id: s.id })}>
            <span className="nm">
              <b>{sessionTitle(s.title, s.id)}</b>
              <em>{job ? "Scheduled job" : s.cwd ? homePath(s.cwd) : s.id}</em>
            </span>
            <span>
              <StatusChip running={s.running} job={job} />
            </span>
            <span className="ag">
              <i className={`ad ${job ? "violet" : "orange"}`} />
              {modelLabel(s.model)}
            </span>
            <span className="mono">
              {s.updated_at - s.created_at >= 1 ? duration(s.updated_at - s.created_at) : "–"}
            </span>
            <span className="mut">{ago(s.updated_at)}</span>
          </button>
        );
      })}
    </div>
  );
}

function StatusChip({ running, job }: { running?: boolean; job: boolean }) {
  if (running)
    return (
      <i className="chip run">
        <Spinner />
        running
      </i>
    );
  return job ? <i className="chip wait">job</i> : <i className="chip ok">done</i>;
}

function RunningCard({
  sessions,
  jobs,
  go,
}: {
  sessions: SessionSummary[];
  jobs: Job[];
  go: (r: Route) => void;
}) {
  const { status } = useGary();
  const running = new Set(status?.running_turns ?? []);
  const live = sessions.filter((s) => running.has(s.id) || s.running);
  const upcoming = jobs
    .filter((j) => j.enabled && j.next_run_at)
    .sort((a, b) => (a.next_run_at ?? 0) - (b.next_run_at ?? 0))
    .slice(0, 3);
  const recentRuns = jobs
    .filter((j) => j.last_run)
    .sort((a, b) => (b.last_run?.started_at ?? 0) - (a.last_run?.started_at ?? 0))
    .slice(0, 2);
  return (
    <div className="card glass" data-testid="running-card">
      <div className="ch">
        <b>Running now</b>
        <em className={live.length ? "o" : ""}>{live.length ? `${live.length} active` : "idle"}</em>
      </div>
      {live.map((s) => (
        <button className="job" key={s.id} onClick={() => go({ name: "chat", id: s.id })}>
          <div className="jt">
            <b>{sessionTitle(s.title, s.id)}</b>
            <span className="mono">{ago(s.created_at)}</span>
          </div>
          <div className="js">
            <Spinner />
            {modelLabel(s.model)} is answering
          </div>
        </button>
      ))}
      {live.length === 0 && <div className="none">Nothing is running. Gary is waiting.</div>}
      <div className="steps">
        {recentRuns.map((job) => {
          const run = job.last_run!;
          const ok = run.status === "ok";
          return (
            <div className={`stp ${run.status === "running" ? "now" : ok ? "done" : "done bad"}`} key={`r-${job.id}`}>
              {run.status === "running" ? <Spinner /> : <Icon name={ok ? "check" : "x"} small />}
              <span>{job.name}</span>
              <em className="mono">{ago(run.started_at)}</em>
            </div>
          );
        })}
        {upcoming.map((job) => (
          <div className="stp" key={`n-${job.id}`}>
            <i className="ring" />
            <span>{job.name}</span>
            <em className="mono">{until(job.next_run_at!)}</em>
          </div>
        ))}
        {jobs.length === 0 && <div className="stp"><i className="ring" /><span>No jobs scheduled</span></div>}
      </div>
    </div>
  );
}

const PLAN_LABEL: Record<string, string> = {
  five_hour: "5-hour window",
  seven_day: "Week, all models",
  seven_day_opus: "Week, Opus",
  seven_day_sonnet: "Week, Sonnet",
};
const PLAN_DOTS = 32;

/** The Claude subscription: how much of each window is used and how much is left. */
function PlanCard({ windows }: { windows: PlanWindow[] }) {
  const first = windows[0];
  return (
    <div className="card glass plan" data-testid="plan-card">
      <div className="ch">
        <b>Claude plan</b>
        <em className={first.percent >= 80 ? "o" : ""}>{Math.round(first.left)} % left now</em>
      </div>
      {windows.map((w) => {
        const lit = Math.round((Math.min(100, Math.max(0, w.percent)) / 100) * PLAN_DOTS);
        return (
          <div className="pw" key={w.key} data-testid={`plan-${w.key}`}>
            <div className="pl">
              <span>{PLAN_LABEL[w.key] ?? w.label}</span>
              <span className="mono">
                <b className={w.percent >= 80 ? "hot" : ""}>{Math.round(w.percent)} %</b> used
                <i> · </i>
                {Math.round(w.left)} % left
              </span>
            </div>
            <div
              className="pdots"
              role="meter"
              aria-label={`${PLAN_LABEL[w.key] ?? w.label}, ${Math.round(w.percent)} percent used`}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(w.percent)}
            >
              {Array.from({ length: PLAN_DOTS }, (_, i) => (
                <i key={i} className={i < lit ? (w.percent >= 80 ? "on hot" : "on") : ""} />
              ))}
            </div>
            <div className="pr">{resetsIn(w.resets_at)}</div>
          </div>
        );
      })}
    </div>
  );
}

/** This month's tokens, and the month as one strip of small squares, a square per day. */
function UsageCard({
  daily,
  month,
  topModel,
}: {
  daily: { day: string; total_tokens: number }[] | null;
  /** The month's total from the daemon; worked out from the days when it does not send it. */
  month: number | null;
  topModel: string | null;
}) {
  const grid = useMemo(() => monthGrid(daily), [daily]);
  const [tip, setTip] = useState<{ cell: MonthCell; x: number; y: number } | null>(null);
  const [width, setWidth] = useState(0);
  const frame = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const element = frame.current;
    if (!element) return;
    setWidth(element.clientWidth);
    if (typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(() => setWidth(element.clientWidth));
    watch.observe(element);
    return () => watch.disconnect();
  }, []);
  const layout = stripLayout(width || 340, grid.days.length);
  const total = month ?? (daily ? grid.total : null);
  const name = new Date(grid.year, grid.month, 1).toLocaleDateString("en-GB", {
    month: "long",
  });
  const show = (cell: MonthCell, target: HTMLElement) => {
    const box = target.getBoundingClientRect();
    const strip = target.closest(".ustrip")?.getBoundingClientRect();
    if (!strip) return;
    setTip({ cell, x: box.left - strip.left + box.width / 2, y: box.top - strip.top });
  };
  const words = (cell: MonthCell) =>
    `${cellDate(cell)} · ${cell.future ? "to come" : `${compactNumber(cell.tokens)} tokens`}`;
  return (
    <div className="card glass ucard" data-testid="usage-card">
      <div className="ch">
        <b>Usage this month</b>
        <em>{topModel ? modelLabel(topModel) : ""}</em>
      </div>
      <div className="ubig">
        <span className="big mono">
          {total === null ? "–" : compactNumber(total)}
          <small>tokens</small>
        </span>
        <span className="umonth mono" data-testid="usage-month-name">
          {name}
        </span>
      </div>
      <div className="uframe" ref={frame}>
        {daily ? (
          <div
            className="ustrip"
            style={
              {
                "--cols": layout.columns,
                "--cell": `${layout.cell}px`,
              } as React.CSSProperties
            }
            role="group"
            aria-label={`Tokens per day in ${name}`}
            data-testid="usage-month"
            data-rows={layout.rows}
            onMouseLeave={() => setTip(null)}
          >
            {grid.days.map((cell, i) => {
              const row = Math.floor(i / layout.columns);
              const column = (i % layout.columns) + 1;
              return (
                <Fragment key={cell.day}>
                  <i
                    className={`ucell l${cell.level}${cell.today ? " today" : ""}${cell.future ? " future" : ""}`}
                    style={{
                      gridColumn: column,
                      gridRow: row * 2 + 1,
                      ...(cell.future ? {} : { background: LEVEL_COLOURS[cell.level] }),
                    }}
                    tabIndex={0}
                    role="img"
                    aria-label={words(cell)}
                    data-day={cell.day}
                    data-level={cell.level}
                    onMouseEnter={(e) => show(cell, e.currentTarget)}
                    onFocus={(e) => show(cell, e.currentTarget)}
                    onBlur={() => setTip(null)}
                  />
                  {labelledDay(cell.date) && (
                    <span
                      className="unum mono"
                      style={{ gridColumn: column, gridRow: row * 2 + 2 }}
                      aria-hidden="true"
                    >
                      {cell.date}
                    </span>
                  )}
                </Fragment>
              );
            })}
            {tip && (
              <span
                className="utip mono"
                role="tooltip"
                style={{ left: tip.x, top: tip.y }}
                data-testid="usage-tip"
              >
                {words(tip.cell)}
              </span>
            )}
          </div>
        ) : (
          <div className="ustrip-wait" />
        )}
      </div>
      <div className="ufoot">
        <MonthFacts grid={grid} />
        <span className="ulegend" aria-label="Fewer tokens to more">
          Less
          {LEVEL_COLOURS.map((colour, level) => (
            <i key={level} style={{ background: colour }} />
          ))}
          More
        </span>
      </div>
    </div>
  );
}

/** Under the strip: the busiest day, how many days had any use, and the average of those. */
function MonthFacts({ grid }: { grid: ReturnType<typeof monthGrid> }) {
  const cells = grid.days.filter((c) => !c.future);
  const used = cells.filter((c) => c.tokens > 0);
  const busiest = used.reduce<MonthCell | null>(
    (best, c) => (!best || c.tokens > best.tokens ? c : best),
    null,
  );
  return (
    <dl className="ufacts" data-testid="usage-facts">
      <div>
        <dt>Busiest</dt>
        <dd className="mono">
          {busiest ? `${cellDate(busiest).replace(/ \w+$/, "")} · ${compactNumber(busiest.tokens)}` : "–"}
        </dd>
      </div>
      <div>
        <dt>Days used</dt>
        <dd className="mono">
          {used.length} of {cells.length}
        </dd>
      </div>
      <div>
        <dt>Average</dt>
        <dd className="mono">
          {used.length ? compactNumber(Math.round(grid.total / used.length)) : "–"}
        </dd>
      </div>
    </dl>
  );
}

const DAEMON: QuiffState[] = ["idle", "working", "sleeping"];

/** Gary's card: every agent with Quiff in its colour, then the daemon's own facts. */
function StatusCard({
  memoryTotal,
  memoryError,
  onTalk,
}: {
  memoryTotal: number | null;
  memoryError: Error | null;
  /** Start a new chat with an agent. */
  onTalk?: (agent: string) => void;
}) {
  const { status, health, online, client } = useGary();
  const api = health.api ?? 1;
  const listed = useAgents(client, api, 4000);
  const busy = Boolean(status?.running_turns.length);
  // an older daemon has no agents to list: Gary alone, from the status
  const agents: Agent[] = listed.length
    ? listed
    : [{ ...GARY, model: status?.model ?? "", state: busy ? "working" : "idle" }];
  const servers = status ? Object.keys(status.mcp.servers).length : 0;
  const errors = status ? Object.keys(status.mcp.errors).length : 0;
  return (
    <div className="card glass" data-testid="status-card">
      <div className="ch">
        <b>{agents.length > 1 ? "Agents" : "Gary"}</b>
        <em>
          v{health.version}
          {status ? ` · up ${uptime(status.uptime_seconds)}` : ""}
        </em>
      </div>
      <div className={`agents n${Math.min(agents.length, 4)}`} data-testid="agent-tiles">
        {agents.map((agent) => {
          const state = !online ? "offline" : agent.state;
          const mood: QuiffState = state === "offline" ? "sleeping" : state === "working" ? "working" : "idle";
          return (
            <div
              className={`agt${onTalk ? " talk" : ""}`}
              key={agent.id}
              data-testid="agent-tile"
              data-agent={agent.id}
              data-state={state}
              {...(onTalk
                ? {
                    role: "button",
                    tabIndex: 0,
                    title: `Talk to ${agent.name}`,
                    onClick: () => onTalk(agent.id),
                    onKeyDown: (e: React.KeyboardEvent) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onTalk(agent.id);
                      }
                    },
                  }
                : {})}
            >
              <div
                className="aav quiffy"
                style={{ "--agent": agent.colour } as React.CSSProperties}
                data-testid={agent.id === "gary" ? "home-quiff" : undefined}
                data-state={mood}
              >
                <Quiff state={mood} size="compact" scale={2} states={DAEMON} colour={agent.colour} title={agent.name} />
              </div>
              <b className="agn">{agent.name}</b>
              <small className="mono">{agent.model ? modelLabel(agent.model) : "–"}</small>
              <span>
                <i className={state === "offline" ? "errd" : state === "working" ? "okd" : "idd"} />
                {state}
              </span>
            </div>
          );
        })}
      </div>
      <div className="facts">
        <span title="MCP servers">
          <Icon name="plug" small />
          <b>{servers} MCP</b>
          <i className={errors ? "errd" : servers ? "okd" : "idd"} />
          {errors ? `${errors} down` : servers ? "all up" : "none"}
        </span>
        <span title="Memories">
          <Icon name="memory" small />
          <b>{memoryTotal !== null ? compactNumber(memoryTotal) : status?.memory ? "–" : "Off"}</b>
          <i className={memoryError ? "errd" : status?.memory ? "okd" : "idd"} />
          {memoryError ? "not answering" : status?.memory ? "memories" : "memory"}
        </span>
      </div>
    </div>
  );
}
