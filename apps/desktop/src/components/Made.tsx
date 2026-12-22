/** Gary's own page (docs/design/orchestrator.md): its head, the cards of what he sends to his
 * sessions and what comes back, the panel of his sessions, and the line over one he made. */

import { useState, type ReactNode } from "react";
import { agentOf, useAgents } from "../lib/agents";
import type { Agent } from "../lib/api";
import { useGary } from "../lib/context";
import { allMade, madeSummary, useMade, type MadeSession, type MadeState, type MadeWork } from "../lib/made";
import { markOf, unseen } from "../lib/marks";
import { part } from "../lib/parts";
import { ago } from "../lib/strings";
import type { MadeItem } from "../lib/transcript";
import { ChatMark } from "./ChatMark";
import { GaryMark } from "./GaryMark";
import { Icon, Spinner } from "./Icons";
import { Quiff } from "./Quiff";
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
}: {
  made: MadeState;
  name: string;
  /** What he does himself, while a turn runs in his own chat. */
  turn?: TurnQuiffState | null;
  /** The words for that: the state and the seconds, or what memory does after it. */
  status?: ReactNode;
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
              {works && ","}
            </b>
          )}
          {works}
          {!waits && !works && !turn && "Tell him what you want done. He hands it to a session and reports here."}
          {status}
        </p>
      </div>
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
  const made = useMade(client, health.api ?? 1, 0);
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

const GROUPS: [MadeWork, string][] = [
  ["waiting", "Waiting on you"],
  ["working", "Working"],
  ["idle", "Idle"],
];

/** The right panel: his sessions by state, or what else stands beside a chat (its second tab). */
export function MadePanel({
  made,
  name,
  current,
  front,
  tab,
  setTab,
  open,
  onClose,
}: {
  made: MadeState;
  name: string;
  /** The session in the middle, null for his own chat. */
  current: string | null;
  /** This window is the one in front: what is open in it is seen. */
  front: boolean;
  tab: "sessions" | "context";
  setTab: (tab: "sessions" | "context") => void;
  open: (id: string) => void;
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
            {GROUPS.map(([state, title]) => {
              const rows = made[state].filter(shown);
              if (!rows.length) return null;
              return (
                <section key={state} className={`ggroup ${state}`} data-testid="made-group" data-state={state}>
                  <h4>
                    {title}
                    <i>{rows.length}</i>
                  </h4>
                  {rows.map((session) => {
                    const seen = front && session.id === current;
                    const news = unseen(markOf({ unread: session.unread }, seen)) && state === "idle";
                    return (
                      <button
                        key={session.id}
                        className={`gsrow ${state}${session.id === current ? " sel" : ""}${news ? " unread" : ""}`}
                        aria-current={session.id === current ? "true" : undefined}
                        onClick={() => open(session.id)}
                        data-testid="made-row"
                        {...part("session")}
                      >
                        <StateIcon session={session} seen={seen} />
                        <span className="gst">{session.title || "Untitled"}</span>
                        <em>{ago(session.last_activity)}</em>
                        <span className="gsl" title={session.status}>
                          {session.status}
                        </span>
                        <AgentName agent={agentOf(agents, session.agent)} />
                      </button>
                    );
                  })}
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
    </div>
  );
}
