/** Home: ask Gary, see what runs, recent sessions, usage and status. Every number is real. */

import { useMemo, useRef, useState } from "react";
import { HomeMemory } from "../components/HomeMemory";
import { Icon, Spinner } from "../components/Icons";
import { Quiff } from "../components/Quiff";
import type { QuiffState } from "../lib/quiff";
import { AgentPicker, ModelPicker } from "../components/Pickers";
import { TopBar, uptime } from "../components/Shell";
import { ATTACH_API, VOICE_API, type PlanWindow, type SessionSummary, type VoiceSettings } from "../lib/api";
import { requestVoice, voiceKey } from "../lib/voice";
import { handOff, openSettings, useGary, type Route } from "../lib/context";
import { centreOf, pageWave } from "../lib/wave";
import { GARY, useAgents } from "../lib/agents";
import type { Agent } from "../lib/api";
import { useCached, useThemeStamp } from "../lib/hooks";
import { cacheKey } from "../lib/cache";
import { cellDate, levelColours } from "../lib/usageMonth";
import { halfGrid, type YearCell } from "../lib/usageHalf";
import { PLAN_LABEL, PLAN_REFRESH_MS, PLAN_USAGE_DAYS, PLAN_USAGE_KEY } from "../lib/plan";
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
} from "../lib/strings";
import { AttachButtons, PendingFiles, usePendingFiles } from "../components/Attachments";
import { MessageInput } from "../components/MessageInput";
import { loadDraft, saveDraft } from "../lib/drafts";
import { AUTO, AUTO_COMMANDS, hasAuto, slashRoute } from "../lib/auto";
import { AutoSwitch } from "../components/AutoSwitch";
import { AutoUsage } from "../components/AutoUsage";
import { part } from "../lib/parts";

type Filter = "all" | "chats" | "jobs";

const CHECK_SERVER =
  "Check this machine: free RAM, disk use per mount and the busiest processes. Short answer.";

export function Home({ go }: { go: (r: Route) => void }) {
  const { client, status, version, touch, health } = useGary();
  const agents = useAgents(client, health.api ?? 1);
  const [agentId, setAgentId] = useState("gary");
  const agent = agents.find((a) => a.id === agentId) ?? agents[0] ?? GARY;
  // what is typed stays when Home is left and opened again
  const [text, setText] = useState(() => loadDraft("home"));
  const type = (value: string) => {
    setText(value);
    saveDraft("home", value);
  };
  const [model, setModel] = useState<string | null>(null);
  /** Auto: where this first message goes for once. */
  const [pick, setPick] = useState<"auto" | "smart" | "fast">("auto");
  const [sending, setSending] = useState(false);
  const sendButton = useRef<HTMLButtonElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const box = useRef<HTMLTextAreaElement>(null);
  const canAttach = (health.api ?? 1) >= ATTACH_API;
  // read now, so the mic button can open voice mode inside its own tap
  const voiceApi = (health.api ?? 1) >= VOICE_API;
  useCached<VoiceSettings>(voiceApi ? voiceKey(client) : null, () => client.voice(), [client], undefined, { persist: true });
  const pending = usePendingFiles(client, setError);

  // every card opens with what it showed last time (lib/cache.ts) and refreshes behind it
  const keep = { persist: true };
  const sessions = useCached(cacheKey(client, "sessions:30"), () => client.sessions(30), [client, version], 10_000, keep);
  // every day of this half of the year (January to June, or July to December)
  const usage = useCached(
    cacheKey(client, PLAN_USAGE_KEY),
    () => client.usage(PLAN_USAGE_DAYS),
    [client, version],
    PLAN_REFRESH_MS,
    keep,
  );
  const memory = useCached(
    status?.memory ? cacheKey(client, "memory:stats:") : null,
    () => (status?.memory ? client.memoryStats() : Promise.resolve(null)),
    [client, status?.memory, version],
    60_000,
    keep,
  );

  // Auto (API 34): picked here, or what the agent's new chats start in
  const autoApi = hasAuto(health.api);
  const inAuto = autoApi && (model === AUTO || (model === null && agent.auto === true));
  const chosenModel = inAuto ? AUTO : (model ?? (agent.model || status?.model) ?? "");
  const hello = greeting();

  const send = async (prompt: string, withFiles = true, from: Element | null = sendButton.current) => {
    let clean = prompt.trim();
    const attachments = withFiles ? pending.ready : [];
    // Auto: "/smart ..." and "/fast ..." are the switch, written out; a bare "/smart" has no
    // message to ask about in a chat that does not exist yet, so it stays as typed
    let route: "smart" | "fast" | undefined;
    if (withFiles && inAuto) {
      const slash = slashRoute(clean);
      if (slash && slash.route !== "again") {
        route = slash.route;
        clean = slash.text;
      } else if (pick !== "auto") {
        route = pick;
      }
    }
    if ((!clean && !attachments.length) || sending || (withFiles && pending.uploading)) return;
    setSending(true);
    setError(null);
    const origin = centreOf(from);
    try {
      const session = await client.createSession({
        ...(model ? { model } : {}),
        ...(agent.id !== "gary" ? { agent: agent.id } : {}),
      });
      handOff(session.id, { text: clean, attachments, ...(route ? { route } : {}) });
      // one wave of pixels rolls out from the button: ahead of it Home, behind it the new chat
      const wave = pageWave(origin, document.querySelector<HTMLElement>(".main"));
      if (withFiles) {
        type("");
        pending.clear();
        setPick("auto");
      }
      touch();
      go({ name: "chat", id: session.id });
      wave?.();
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
        <div className="hgrid" {...part("home-columns")}>
          <section className="center">
            <div className="greet" {...part("greeting")}>
              <i />
              {hello.hello}
            </div>
            <h1 {...part("heading")}>
              {hello.headline[0]}
              <br />
              {hello.headline[1]}
            </h1>
            <div className="prompt glass" {...part("composer")}>
              <PendingFiles files={pending.files} onRemove={pending.remove} />
              <MessageInput
                boxRef={box}
                rows={2}
                value={text}
                placeholder={`Ask ${agent.name}, or give ${agent.id === "gary" ? "him" : "it"} a job …`}
                ariaLabel={`Ask ${agent.name}`}
                onChange={type}
                onFiles={canAttach ? pending.add : undefined}
                menu="down"
                commands={inAuto ? AUTO_COMMANDS : undefined}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    void send(text);
                  }
                }}
              />
              <div className="prow">
                <div className="pchips">
                  {canAttach && <AttachButtons onFiles={pending.add} onPaste={() => void pending.paste()} />}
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
                    <ModelPicker
                      model={chosenModel}
                      onPick={(picked) => {
                        setModel(picked);
                        if (picked !== AUTO) setPick("auto");
                      }}
                      className="pc"
                      up={false}
                      auto={autoApi}
                    />
                  )}
                  {inAuto && <AutoSwitch pick={pick} onPick={setPick} />}
                  {error && <span className="row-note err">{error}</span>}
                </div>
                {voiceApi && (
                  <button
                    {...part("button")} className="ab mic"
                    onClick={() => {
                      // voice mode opens in a new chat, inside this tap (sound needs it)
                      requestVoice(client);
                      go({ name: "chat", id: null, ...(agent.id !== "gary" ? { agent: agent.id } : {}) });
                    }}
                    aria-label="Talk with Gary"
                    title="Talk with Gary (Ctrl Shift Space)"
                    data-testid="home-voice"
                    {...part("composer-mic", "button")}
                  >
                    <Icon name="mic" small />
                  </button>
                )}
                <button
                  className="gen"
                  {...part("composer-send", "button", "button-primary")}
                  ref={sendButton}
                  data-testid="home-send"
                  onClick={() => void send(text)}
                  disabled={(!text.trim() && !pending.ready.length) || pending.uploading || sending}
                >
                  <Icon name="sparkle" small />
                  Send
                </button>
              </div>
            </div>
            <div className="qa" {...part("home-actions")}>
              <button {...part("card")} className="qc glass" onClick={(e) => void send(CHECK_SERVER, false, e.currentTarget)}>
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
                {...part("card")} className="qc glass"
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
              <button {...part("card")} className="qc glass" onClick={() => go({ name: "jobs" })}>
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
            <div className="sh" {...part("section-heading")}>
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
          <section className="rcol" {...part("side-panel")}>
            {usage.data?.plan && usage.data.plan.windows.length > 0 && (
              <PlanCard windows={usage.data.plan.windows} />
            )}
            {autoApi && usage.data?.auto && usage.data.auto.month.turns > 0 && (
              <AutoUsage week={usage.data.auto.week} month={usage.data.auto.month} />
            )}
            <HalfCard daily={usage.data?.daily ?? null} />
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
      <div {...part("card", "table")} className="tbl glass compact" data-testid="sessions-table">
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
    <div {...part("card", "table")} className="tbl glass" data-testid="sessions-table">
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

const PLAN_DOTS = 32;

/** The Claude subscription: how much of each window is used and how much is left. */
function PlanCard({ windows }: { windows: PlanWindow[] }) {
  const first = windows[0];
  return (
    <div {...part("card")} className="card glass plan" data-testid="plan-card">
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

/** This half of the year (January to June, or July to December) as a GitHub-style grid: a
 * column per week, Monday on top. The squares fill the card's width. Tapping or hovering a day
 * says its tokens in the line under the grid. */
function HalfCard({ daily }: { daily: { day: string; total_tokens: number }[] | null }) {
  const grid = useMemo(() => halfGrid(daily), [daily]);
  const [picked, setPicked] = useState<YearCell | null>(null);
  const stamp = useThemeStamp();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const levels = useMemo(levelColours, [stamp]);
  const words = (cell: YearCell) =>
    `${cellDate(cell)} · ${cell.future ? "to come" : `${compactNumber(cell.tokens)} tokens`}`;
  return (
    <div {...part("card")} className="card glass ycard" data-testid="usage-half">
      <div className="ch">
        <b>Usage {grid.label}</b>
        <em className="mono">{daily ? `${compactNumber(grid.total)} tokens` : ""}</em>
      </div>
      <div
        className="ygrid"
        style={{ "--weeks": grid.weeks.length } as React.CSSProperties}
        role="group"
        aria-label={`Tokens per day, ${grid.label}`}
        onMouseLeave={() => setPicked(null)}
      >
        {grid.months.map((m) => (
          <span key={`m${m.column}`} className="ymon" style={{ gridColumn: m.column + 2, gridRow: 1 }}>
            {m.label}
          </span>
        ))}
        {["Mon", "Wed", "Fri"].map((d, i) => (
          <span key={d} className="ywd" style={{ gridColumn: 1, gridRow: i * 2 + 2 }}>
            {d}
          </span>
        ))}
        {grid.weeks.map((week, w) =>
          week.map((cell, d) =>
            cell === null ? null : (
              <i
                key={cell.day}
                className={`ucell ycell l${cell.level}${cell.today ? " today" : ""}${cell.future ? " future" : ""}`}
                style={{
                  gridColumn: w + 2,
                  gridRow: d + 2,
                  ...(cell.future ? {} : { background: levels[cell.level] }),
                }}
                tabIndex={0}
                role="img"
                aria-label={words(cell)}
                data-day={cell.day}
                data-level={cell.level}
                onMouseEnter={() => setPicked(cell)}
                onFocus={() => setPicked(cell)}
                onClick={() => setPicked(cell)}
                onBlur={() => setPicked(null)}
              />
            ),
          ),
        )}
      </div>
      <div className="yday mono" data-testid="usage-day">
        {picked ? words(picked) : "\u00a0"}
      </div>
      <div className="ufoot">
        <dl className="ufacts" data-testid="usage-facts">
          <div>
            <dt>Busiest</dt>
            <dd className="mono">
              {grid.busiest
                ? `${cellDate(grid.busiest).replace(/^\w+ /, "")} · ${compactNumber(grid.busiest.tokens)}`
                : "–"}
            </dd>
          </div>
          <div>
            <dt>Days used</dt>
            <dd className="mono">{grid.used}</dd>
          </div>
          <div>
            <dt>Streak</dt>
            <dd className="mono">
              {grid.streak} / {grid.longest}
            </dd>
          </div>
        </dl>
        <span className="ulegend" aria-label="Fewer tokens to more">
          Less
          {levels.map((colour, level) => (
            <i key={level} style={{ background: colour }} />
          ))}
          More
        </span>
      </div>
    </div>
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
    <div {...part("card")} className="card glass" data-testid="status-card">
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
              <small className="mono">{hasAuto(health.api) && agent.auto ? "Auto" : agent.model ? modelLabel(agent.model) : "–"}</small>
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
