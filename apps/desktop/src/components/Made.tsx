/** An orchestrator's page (docs/design/orchestrator.md), each one's from API 40, Gary's one before
 * that: its head, the cards of what it sends to its sessions and what comes back, the panel of its
 * sessions and their artifacts, and the line over one it made. */

import { useState, type ReactNode } from "react";
import { agentOf, useAgents } from "../lib/agents";
import type { Agent, Orchestrator } from "../lib/api";
import { kindChip, kindIcon } from "../lib/artifacts";
import { cacheKey, invalidate } from "../lib/cache";
import { parseRoute, useGary } from "../lib/context";
import { allMade, madeSummary, resolvedText, useMade, type MadeSession, type MadeState, type MadeWork } from "../lib/made";
import { markOf, unseen } from "../lib/marks";
import { putOrchestrator } from "../lib/orchestrators";
import { part } from "../lib/parts";
import { ago, modelLabel } from "../lib/strings";
import type { MadeItem } from "../lib/transcript";
import { ChatMark } from "./ChatMark";
import { GaryMark } from "./GaryMark";
import { Icon, Spinner } from "./Icons";
import { Quiff } from "./Quiff";
import { RowMenu, RowMore, useRowMenu } from "./RowMenu";
import type { TurnQuiffState } from "./Transcript";

/** An agent by its colour and name, wherever one of Gary's sessions is named. */
function AgentName({ agent }: { agent: Agent }) {
  return (
    <i className="gagent">
      <i className="agent-dot" style={{ "--agent": agent.colour } as React.CSSProperties} aria-hidden="true" />
      {agent.name}
    </i>
  );
}

function WaitIcon({ on }: { on?: string | null }) {
  return (
    <span className="tic wait" role="img" aria-label="waits on you">
      <Icon name={on === "approval" ? "shield" : "ask"} small />
    </span>
  );
}

/** A session's state in the panel: the same colours as the mark in the chat list. */
function StateIcon({ session, seen }: { session: MadeSession; seen: boolean }) {
  // one that failed waits on the owner too, until he has seen it (API 40)
  if (session.state === "waiting" && !session.waiting_on)
    return (
      <span className="tic err" role="img" aria-label="ended with an error">
        <Icon name="x" small />
      </span>
    );
  if (session.state === "waiting") return <WaitIcon on={session.waiting_on} />;
  if (session.state === "working")
    return (
      <span className="tic run" role="img" aria-label="working">
        <Spinner />
      </span>
    );
  const mark = markOf({ unread: session.unread, unread_error: session.unread_error }, seen);
  if (unseen(mark))
    return (
      <span className="tic plain">
        <ChatMark mark={mark} />
      </span>
    );
  return (
    <span className="tic stop" role="img" aria-label="done">
      <Icon name="check" small />
    </span>
  );
}

/** The top of the page: him, and what his sessions need or do. */
export function GaryHead({
  made,
  name,
  turn,
  status,
  onSettings,
}: {
  made: MadeState;
  name: string;
  /** What he does himself, while a turn runs in his own chat. */
  turn?: TurnQuiffState | null;
  /** The words for that: the state and the seconds, or what memory does after it. */
  status?: ReactNode;
  /** Its settings, behind the gear (API 40). */
  onSettings?: () => void;
}) {
  const { waits, works } = madeSummary(made);
  return (
    <header className="ghead" data-testid="gary-head" {...part("gary-head")}>
      <span className="gface">
        <Quiff
          state={turn ? turn.state : made.working.length ? "working" : "idle"}
          size="full"
          scale={2}
          title={name}
          onShow={turn?.onShow}
        />
      </span>
      <div className="gtitle">
        <h1 data-testid="chat-title">{name}</h1>
        <p data-testid="gary-state">
          {waits && (
            <b>
              {waits}
              {works && ", "}
            </b>
          )}
          {works}
          {!waits &&
            !works &&
            !turn &&
            (onSettings
              ? "Say what you want done. It goes to a session, and the answer comes here."
              : "Tell him what you want done. He hands it to a session and reports here.")}
          {status}
        </p>
      </div>
      {onSettings && (
        <button
          {...part("button", "button-icon")}
          className="tb ggear"
          aria-label={`${name}: settings`}
          title="Settings"
          onClick={onSettings}
          data-testid="orchestrator-gear"
        >
          <Icon name="settings" small />
        </button>
      )}
    </header>
  );
}

const BACK: Record<string, string> = {
  done: "answered",
  failed: "failed",
  stopped: "was stopped",
  restarted: "was cut off by a restart",
};

/** Whether this row is something that goes out (a session started, a message sent) or came back. */
export const goesOut = (item: MadeItem) => item.act === "started" || item.act === "asked";

/** A run of calls to his sessions, or of what came back from them: one panel, a row for each, and
 * each opens its session. */
export function SessionCards({ rows, openSession }: { rows: MadeItem[]; openSession?: (id: string) => void }) {
  const { client, health } = useGary();
  const agents = useAgents(client, health.api ?? 1);
  // what is known of them now, without asking: from API 40 the page they are on is in the address
  const route = parseRoute(window.location.hash);
  const made = useMade(client, health.api ?? 1, 0, 0, route.name === "orchestrators" ? (route.id ?? null) : null);
  const known = allMade(made);
  return (
    <div className="gcalls glass" {...part("session-cards")} data-testid="made-cards">
      {rows.map((row) => {
        const now = known.find((s) => s.id === row.session);
        const out = goesOut(row);
        // answered since: the card says that it waited, without the colour of something to do
        const waits = row.act === "waits" && (!made.loaded || now?.state === "waiting");
        const agent = agents.find((a) => a.id === row.agent || a.name === row.agent) ?? (now ? agentOf(agents, now.agent) : null);
        const verb = row.act === "waits" ? (waits ? "waits on you" : "waited on you") : (BACK[row.act] ?? "answered");
        const bad = row.act === "failed";
        return (
          <button
            key={row.key}
            className={`gcall ${waits ? "waits" : row.act === "waits" ? "waited" : row.act}`}
            onClick={() => row.session && openSession?.(row.session)}
            disabled={!row.session || !openSession}
            data-testid="made-card"
            data-act={row.act}
          >
            {waits ? (
              <WaitIcon on={now?.waiting_on} />
            ) : (
              <span className={`tic ${out ? "out" : bad ? "err" : row.act === "done" ? "ok" : "stop"}`} aria-hidden="true">
                {row.status === "running" ? (
                  <Spinner />
                ) : (
                  <Icon name={row.act === "started" ? "plus" : row.act === "asked" ? "send" : bad ? "x" : row.act === "done" ? "check" : "ask"} small />
                )}
              </span>
            )}
            <span className="gct">
              <span className="gcl">
                {out && <em>{row.act === "started" ? "Started" : "Asked"}</em>}
                <b>{now?.title || row.title || "A session"}</b>
                {!out && <em>{verb}</em>}
                {row.act === "started" && agent && <em>with</em>}
                {agent && <AgentName agent={agent} />}
              </span>
              {row.act !== "started" && row.text && (
                <span className="gcs" title={row.text}>
                  {row.text}
                </span>
              )}
            </span>
            <Icon name="chevron" small className="gcc" />
          </button>
        );
      })}
    </div>
  );
}

/** Over the transcript of a session Gary made: whose it is, and that the owner can write in it. */
export function MadeStrip({ name, agent, onPage }: { name: string; agent: string; onPage?: () => void }) {
  return (
    <div className="gstrip" data-testid="made-strip">
      <GaryMark label={name} />
      <span>
        {name} made this session. What you write goes straight to {agent === name ? "it" : agent}.
      </span>
      {onPage && (
        <button className="kopen" onClick={onPage} data-testid="to-gary">
          {name}'s page
        </button>
      )}
    </div>
  );
}

/** Over the conversation of an orchestrator that was put away. */
export function ArchivedStrip({ one }: { one: Orchestrator }) {
  const { client } = useGary();
  const [problem, setProblem] = useState<string | null>(null);
  return (
    <div className="gstrip" data-testid="archived-strip">
      <Icon name="archive" small />
      <span>{problem ?? "Archived. Its jobs deliver to the Inbox."}</span>
      <button
        className="kopen"
        onClick={() =>
          client.changeOrchestrator(one.id, { archived: false }).then(
            (next) => putOrchestrator(client, next),
            (error: Error) => setProblem(error.message),
          )
        }
        data-testid="bring-back"
      >
        Bring back
      </button>
    </div>
  );
}

/** How many of its sessions' artifacts show before "N more". */
const ARTIFACTS_SHOWN = 3;

/** What its sessions made, over their groups, the newest first. */
function MadeArtifacts({ made, open }: { made: MadeState; open: (id: string) => void }) {
  const [all, setAll] = useState(false);
  const more = made.artifacts.length - ARTIFACTS_SHOWN;
  const sessions = allMade(made);
  return (
    <section className="ggroup garts" data-testid="made-artifacts" {...part("session-artifacts")}>
      <h4>
        Artifacts
        <i>{made.artifacts.length}</i>
      </h4>
      {(all ? made.artifacts : made.artifacts.slice(0, ARTIFACTS_SHOWN)).map((artifact) => {
        const from = sessions.find((session) => session.id === artifact.session)?.title;
        return (
          <button key={artifact.id} className="gart" onClick={() => open(artifact.id)} title={from ? `From ${from}` : undefined} data-testid="made-artifact">
            <Icon name={kindIcon(artifact.kind)} small />
            <span className="gst">{artifact.title || "Untitled"}</span>
            <em>{kindChip(artifact.kind)}</em>
            <em>{ago(artifact.updated_at)}</em>
          </button>
        );
      })}
      {more > 0 && (
        <button className="smorejobs" onClick={() => setAll(!all)} data-testid="artifacts-more">
          {all ? "Fewer" : `${more} more`}
        </button>
      )}
    </section>
  );
}

const GROUPS: [MadeWork, string][] = [
  ["waiting", "Waiting on you"],
  ["working", "Working"],
  ["idle", "Idle"],
  ["resolved", "Resolved"],
];

/** The right panel: his sessions by state, or what else stands beside a chat (its second tab). */
export function MadePanel({
  made,
  name,
  several = false,
  current,
  front,
  tab,
  setTab,
  open,
  openArtifact,
  onClose,
}: {
  made: MadeState;
  name: string;
  /** API 40: one of several orchestrators; its sessions can be resolved. */
  several?: boolean;
  /** The session in the middle, null for its own conversation. */
  current: string | null;
  /** This window is the one in front: what is open in it is seen. */
  front: boolean;
  tab: "sessions" | "context";
  setTab: (tab: "sessions" | "context") => void;
  open: (id: string) => void;
  openArtifact: (id: string) => void;
  /** Shut the panel, where it is a drawer (a narrow window). */
  onClose: () => void;
}) {
  const { client, health } = useGary();
  const agents = useAgents(client, health.api ?? 1);
  const [query, setQuery] = useState("");
  const q = query.trim().toLowerCase();
  const total = allMade(made).length;
  const shown = (session: MadeSession) =>
    !q || `${session.title} ${session.status} ${agentOf(agents, session.agent).name}`.toLowerCase().includes(q);
  const none = !allMade(made).some(shown);
  const menu = useRowMenu(80);
  const [showResolved, setShowResolved] = useState(false);
  const [problem, setProblem] = useState<{ id: string; text: string } | null>(null);
  const target = allMade(made).find((session) => session.id === menu.id);
  const resolve = async (session: MadeSession) => {
    menu.close();
    setProblem(null);
    try {
      await client.resolveSession(session.id, session.state !== "resolved");
      invalidate(cacheKey(client, "sessions"));
    } catch (error) {
      setProblem({ id: session.id, text: (error as Error).message });
    }
  };
  const row = (session: MadeSession) => {
    const state = session.state;
    const seen = front && session.id === current;
    const news = unseen(markOf({ unread: session.unread }, seen)) && state === "idle";
    const agent = agentOf(agents, session.agent);
    const model = session.model ? modelLabel(session.model) : "";
    // what one that is at work or waits runs on is worth a line; of the rest the tooltip says it
    const lively = Boolean(model) && (state === "waiting" || state === "working");
    const line = state === "resolved" ? resolvedText(session.resolved_by, name) : session.status;
    const inner = (
      <button
        key={session.id}
        className={`gsrow ${state}${state === "waiting" && !session.waiting_on ? " failed" : ""}${session.id === current ? " sel" : ""}${news ? " unread" : ""}`}
        aria-current={session.id === current ? "true" : undefined}
        onClick={() => open(session.id)}
        data-testid="made-row"
        {...part("session")}
      >
        <StateIcon session={session} seen={seen} />
        <span className="gst">{session.title || "Untitled"}</span>
        <em>{ago(session.last_activity)}</em>
        <span className={`gsl${lively ? " wide" : ""}`} title={session.status}>
          {line || (session.unread_error ? "It ended with an error" : "")}
        </span>
        {lively ? (
          <span className="gsm" data-testid="made-model">
            <AgentName agent={agent} />
            <span>{model}</span>
          </span>
        ) : (
          <span title={model || undefined}>
            <AgentName agent={agent} />
          </span>
        )}
      </button>
    );
    if (!several) return inner;
    return (
      <div
        key={session.id}
        className={`srow-w gsrow-w${menu.id === session.id ? " menu" : ""}`}
        onContextMenu={(event) => {
          event.preventDefault();
          menu.open(session.id, event.clientX, event.clientY, event.currentTarget);
        }}
      >
        {inner}
        <RowMore menu={menu} id={session.id} label={`More for ${session.title || "Untitled"}`} testId="made-more-menu" />
        {problem?.id === session.id && (
          <div className="srow-err" role="alert">
            {problem.text}
          </div>
        )}
      </div>
    );
  };
  return (
    <div className={`gpanel${tab === "sessions" ? " full" : ""}`} data-testid="made-panel" {...part("gary-sessions")}>
      <div className="gtop">
        <div className="seg gtabs" role="radiogroup" aria-label="Show">
          <button role="radio" aria-checked={tab === "sessions"} onClick={() => setTab("sessions")}>
            Sessions
          </button>
          <button role="radio" aria-checked={tab === "context"} onClick={() => setTab("context")} data-testid="tab-context">
            Context
          </button>
        </div>
        <button {...part("button", "button-icon")} className="tb gclose" aria-label="Close" onClick={onClose} data-testid="made-close">
          <Icon name="x" small />
        </button>
      </div>
      {tab === "sessions" && (
        <div className="card glass gsess" {...part("card")}>
          {total > 5 && (
            <label className="srch">
              <Icon name="search" small />
              <input
                value={query}
                placeholder={`Search ${name}'s sessions`}
                aria-label={`Search ${name}'s sessions`}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => e.key === "Escape" && setQuery("")}
              />
            </label>
          )}
          <div className="glist">
            {made.artifacts.length > 0 && !q && <MadeArtifacts made={made} open={openArtifact} />}
            {GROUPS.map(([state, title]) => {
              const rows = made[state].filter(shown);
              if (!rows.length) return null;
              return (
                <section key={state} className={`ggroup ${state}`} data-testid="made-group" data-state={state}>
                  {state === "resolved" ? (
                    <button
                      className="ofold"
                      aria-expanded={showResolved || Boolean(q)}
                      onClick={() => setShowResolved((now) => !now)}
                      data-testid="made-resolved"
                    >
                      <Icon name="chevron" small />
                      {title}
                      <i>{rows.length}</i>
                    </button>
                  ) : (
                    <h4>
                      {title}
                      <i>{rows.length}</i>
                    </h4>
                  )}
                  {(state !== "resolved" || showResolved || q) && rows.map(row)}
                </section>
              );
            })}
            {none && (
              <div className="none" data-testid="made-none">
                {!made.loaded ? "Loading …" : q ? "No session matches." : `No sessions yet. ${name} starts one when there is work.`}
              </div>
            )}
          </div>
        </div>
      )}
      {target && (
        <RowMenu menu={menu} label={target.title || "Untitled"} testId="made-menu">
          <button role="menuitem" onClick={() => void resolve(target)} data-testid="made-resolve">
            <Icon name={target.state === "resolved" ? "refresh" : "check"} small />
            {target.state === "resolved" ? "Reopen" : "Resolve"}
          </button>
        </RowMenu>
      )}
    </div>
  );
}
