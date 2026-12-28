/**
 * The sessions beside a chat: search, New chat, and the sessions in groups (Jobs, Pinned, then by
 * time: Today, Yesterday, ...), the open one marked. The orchestrators and their sessions are not
 * among them, but a search finds those and says whose they are (below API 40 the sessions Gary made
 * are a group here). Each row has a menu (the ⋯ button, or a
 * right-click) to rename, pin, fork or delete it; rename edits the title in the row itself, fork
 * opens the new chat, and delete asks there too. While a chat is open, the Claude plan's 5-hour and weekly use sit at its foot.
 * It belongs to Chat; the window itself has no session sidebar.
 */

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { GARY_PAGE_API, ORCHESTRATORS_API, RENAME_API, SESSIONS_API, type SessionSummary } from "../lib/api";
import { forgetChat, routeOf, useGary, type Route } from "../lib/context";
import { agentOf, useAgents } from "../lib/agents";
import { useCached } from "../lib/hooks";
import { cacheKey, invalidate } from "../lib/cache";
import { useInFront } from "../lib/front";
import { markOf, unseen } from "../lib/marks";
import { ofOrchestrator } from "../lib/orchestrators";
import { INBOX_SHOWN, ago, groupSessions, sessionTitle, splitInbox, splitMade, splitMain } from "../lib/strings";
import { FORK_RUNNING, families, forkOffer, keepFolded, readFolded, type Family } from "../lib/fork";
import { ChatMark } from "./ChatMark";
import { askGary } from "./Guard";
import { GaryMark } from "./GaryMark";
import { letGo, movesRow } from "./RowMenu";
import { Icon } from "./Icons";
import { part } from "../lib/parts";

interface MenuAt {
  id: string;
  x: number;
  y: number;
  /** The row it hangs from. */
  row: Element;
}

const MENU_W = 170;

/** Sent on window when a session is renamed ({id, title}), so an open chat shows the new title. */
export const RENAMED_EVENT = "gary:session-renamed";

export function SessionPane({
  current,
  go,
  onOpen,
}: {
  current: string | null;
  go: (r: Route) => void;
  /** A session or New chat was picked (also the one already open). */
  onOpen?: () => void;
}) {
  const { client, version, health, touch } = useGary();
  const api = health.api ?? 1;
  const agents = useAgents(client, api);
  // an older daemon cannot pin or delete: no menu at all
  const manage = api >= SESSIONS_API;
  const canRename = api >= RENAME_API;
  const several = api >= ORCHESTRATORS_API;
  const [query, setQuery] = useState("");
  const [shown, setShown] = useState("");
  const [menu, setMenu] = useState<MenuAt | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const [working, setWorking] = useState<string | null>(null);
  const [problem, setProblem] = useState<{ id: string; text: string } | null>(null);
  // what was just changed, shown before the list comes back
  const [gone, setGone] = useState<Set<string>>(() => new Set());
  const [pins, setPins] = useState<Record<string, boolean>>({});
  const [names, setNames] = useState<Record<string, string>>({});
  const [renaming, setRenaming] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [allJobs, setAllJobs] = useState(false);
  const [allMade, setAllMade] = useState(false);
  const [folded, setFolded] = useState(readFolded);
  const front = useInFront();
  /** Something works or waits: the list is asked more often, so its marks follow. */
  const [busy, setBusy] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => setShown(query.trim()), 200);
    return () => window.clearTimeout(timer);
  }, [query]);

  // the list opens with what it showed last time and refreshes behind it; searches too, but
  // only the plain list is kept across a restart
  const list = useCached(
    cacheKey(client, `sessions:40:${shown}`),
    () => client.sessions(40, shown || undefined, true),
    [client, version, shown, busy],
    shown ? undefined : busy ? 4_000 : 8_000,
    { persist: !shown, group: shown ? "session-search" : undefined, max: 8 },
  );
  useEffect(() => {
    setBusy((list.data?.sessions ?? []).some((s) => s.running || s.waiting_on));
    setPins({});
    setNames({});
  }, [list.data]);

  // the menu closes on a click outside it, on Escape, and when the list scrolls
  useEffect(() => {
    if (!menu) return;
    const close = (event: Event) => {
      if (event instanceof KeyboardEvent && event.key !== "Escape") return;
      if (event.type === "mousedown" && menuRef.current?.contains(event.target as Node)) return;
      if (event.type === "scroll" && !movesRow(event, menu.row)) return;
      setMenu(null);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    window.addEventListener("resize", close);
    document.addEventListener("scroll", close, true);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
      window.removeEventListener("resize", close);
      document.removeEventListener("scroll", close, true);
    };
  }, [menu]);
  useEffect(() => {
    menuRef.current?.querySelector<HTMLButtonElement>("button")?.focus();
  }, [menu]);

  const sessions: SessionSummary[] = (list.data?.sessions ?? [])
    .filter((s) => !gone.has(s.id) && (shown !== "" || api < ORCHESTRATORS_API || !ofOrchestrator(s)))
    .map((s) => (s.id in pins ? { ...s, pinned: pins[s.id] } : s))
    .map((s) => (s.id in names ? { ...s, title: names[s.id] } : s));
  // the Inbox: job chats a run delivered into, apart from the chats (Pinned ones stay pinned)
  // the orchestrator has a page of its own; on an older Gary it stands over all of them
  // (docs/design/orchestrator.md)
  const { main: standing, rest } = splitMain(sessions);
  const main = api >= GARY_PAGE_API ? null : standing;
  const { chats, inbox: delivered } = splitInbox(rest);
  const inbox = delivered.filter((session) => !session.pinned);
  // the sessions Gary made: a group of their own, like Jobs
  const { own, made: garys } = splitMade(chats);
  const made = garys.filter((session) => !session.pinned);
  const pinnedHere = [...delivered, ...garys].filter((session) => session.pinned);
  const mark = (session: SessionSummary) => markOf(session, front && session.id === current);
  const newIn = (rows: SessionSummary[]) => rows.filter((session) => unseen(mark(session))).length;
  const open = (id: string | null) => {
    onOpen?.();
    go({ name: "chat", id });
  };

  const openMenu = (id: string, x: number, y: number, row: Element) => {
    setProblem(null);
    setAsking(null);
    setMenu({
      id,
      row,
      x: Math.max(8, Math.min(x, window.innerWidth - MENU_W - 8)),
      y: Math.max(8, Math.min(y, window.innerHeight - 200)),
    });
  };

  const pin = async (session: SessionSummary) => {
    setMenu(null);
    const next = !session.pinned;
    setPins((p) => ({ ...p, [session.id]: next }));
    try {
      await client.pinSession(session.id, next);
      invalidate(cacheKey(client, "sessions"));
      touch();
    } catch (error) {
      setPins((p) => ({ ...p, [session.id]: !next }));
      setProblem({ id: session.id, text: (error as Error).message });
    }
  };

  // Fork (docs/design/fork.md): the whole chat, from its last answer; the new chat opens and is
  // at the top of the list
  const fork = async (session: SessionSummary) => {
    setMenu(null);
    setProblem(null);
    setWorking(session.id);
    try {
      const made = await client.forkSession(session.id);
      invalidate(cacheKey(client, "sessions"));
      touch();
      open(made.id);
    } catch (error) {
      const status = (error as { status?: number }).status;
      setProblem({ id: session.id, text: status === 409 ? FORK_RUNNING : (error as Error).message });
    } finally {
      setWorking(null);
    }
  };

  const startRename = (session: SessionSummary) => {
    setMenu(null);
    setProblem(null);
    setAsking(null);
    setDraft(session.title || "");
    setRenaming(session.id);
  };

  const rename = async (session: SessionSummary) => {
    const title = draft.split(/\s+/).filter(Boolean).join(" ");
    setRenaming(null);
    if (!title || title === session.title) return;
    const before = session.title;
    setNames((n) => ({ ...n, [session.id]: title }));
    try {
      await client.renameSession(session.id, title);
      window.dispatchEvent(new CustomEvent(RENAMED_EVENT, { detail: { id: session.id, title } }));
      invalidate(cacheKey(client, "sessions"));
      touch();
    } catch (error) {
      setNames((n) => ({ ...n, [session.id]: before }));
      setProblem({ id: session.id, text: (error as Error).message });
    }
  };

  const remove = async (session: SessionSummary) => {
    setWorking(session.id);
    setProblem(null);
    try {
      const yes = await askGary({
        title: "Delete this chat for good?",
        lines: [
          sessionTitle(session.title, session.id),
          "Its messages, its subagents' chats and its uploads go, and its background processes are stopped. It cannot be brought back.",
          ...(session.orchestrator
            ? ["A new, empty orchestrator takes its place. To be without one, hide it in Settings > Features."]
            : []),
        ],
        yes: "Delete",
        danger: true,
      });
      if (!yes) return;
      await client.deleteSession(session.id);
      setGone((g) => new Set(g).add(session.id));
      setAsking(null);
      forgetChat(session.id);
      invalidate(cacheKey(client, "sessions"));
      touch();
      if (session.id === current) open(null);
    } catch (error) {
      const status = (error as { status?: number }).status;
      setProblem({
        id: session.id,
        text: status === 409 ? "It is running. Stop it first." : (error as Error).message,
      });
    } finally {
      setWorking(null);
    }
  };

  // a search answers by relevance, so its hits are not grouped by time
  const row = (session: SessionSummary, family?: { forks?: number; fork?: boolean }) => {
    const title = sessionTitle(session.title, session.id);
    if (asking === session.id) {
      const why = problem?.id === session.id ? problem.text : null;
      return (
        <div
          key={session.id}
          className="srow sask"
          role="group"
          aria-label={`Delete ${title}?`}
          data-testid="session-delete-ask"
        >
          <span className={why ? "bad" : ""}>{why ?? "Delete this chat?"}</span>
          {!why && (
            <button
              {...part("button", "button-danger")} className="ab sm danger solid"
              onClick={() => void remove(session)}
              disabled={working === session.id}
              data-testid="session-delete-confirm"
              autoFocus
            >
              Delete
            </button>
          )}
          <button
            {...part("button")} className="ab sm"
            onClick={() => {
              setAsking(null);
              setProblem(null);
            }}
            data-testid="session-delete-cancel"
          >
            Cancel
          </button>
        </div>
      );
    }
    if (renaming === session.id) {
      return (
        <div key={session.id} className="srow sren" data-testid="session-rename">
          <input
            value={draft}
            maxLength={200}
            aria-label={`Rename ${title}`}
            data-testid="session-rename-input"
            autoFocus
            onFocus={(event) => event.currentTarget.select()}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                void rename(session);
              } else if (event.key === "Escape") {
                event.preventDefault();
                setRenaming(null);
              }
            }}
            onBlur={() => void rename(session)}
          />
        </div>
      );
    }
    const state = mark(session);
    const unread = unseen(state);
    // an orchestrator has its menu in the list of them
    const menus = manage && !(several && session.orchestrator);
    const byGary = session.made_by === "orchestrator";
    // a hit of a search from API 40: whose session it is
    const owner = session.orchestrator_ref?.name ?? (several && session.orchestrator ? "Orchestrator" : null);
    return (
      <div
        key={session.id}
        className={`srow-w${menu?.id === session.id ? " menu" : ""}${family?.fork ? " sfork" : ""}${family?.forks ? " sforks" : ""}`}
        {...part("session")}
        data-testid="session-row"
        data-fork={family?.fork ? "true" : undefined}
        data-pinned={session.pinned ? "true" : undefined}
        data-orchestrator={session.orchestrator ? "true" : undefined}
        data-unread={unread ? "true" : undefined}
        data-made={byGary && !owner ? "true" : undefined}
        data-owner={owner ? "true" : undefined}
        onContextMenu={
          menus
            ? (event) => {
                event.preventDefault();
                openMenu(session.id, event.clientX, event.clientY, event.currentTarget);
              }
            : undefined
        }
      >
        <button
          className={`srow${session.id === current ? " sel" : ""}${unread ? " unread" : ""}`}
          aria-current={session.id === current ? "true" : undefined}
          onClick={(event) => {
            letGo(event);
            onOpen?.();
            go(ofOrchestrator(session) ? routeOf(session) : { name: "chat", id: session.id });
          }}
          title={session.snippet ? session.snippet.replace(/[[\]]/g, "") : session.title}
        >
          <ChatMark mark={state} waitingOn={session.waiting_on} />
          {byGary && !owner && <GaryMark />}
          <span>{title}</span>
          {owner && (
            <i className="sowner" data-testid="session-orchestrator">
              <Icon name="lead" small />
              <span>{owner}</span>
            </i>
          )}
          {!owner && session.agent && (byGary || session.agent !== "gary") && (
            <i
              className="sagent"
              style={
                {
                  "--agent": agentOf(agents, session.agent).colour,
                } as React.CSSProperties
              }
              data-testid="session-agent"
            >
              {agentOf(agents, session.agent).name}
            </i>
          )}
          <em>{ago(session.job ? (session.delivered_at ?? session.updated_at) : session.updated_at)}</em>
        </button>
        {menus && (
          <button
            className="smore"
            aria-label={`More for ${title}`}
            aria-haspopup="menu"
            aria-expanded={menu?.id === session.id}
            title={canRename ? "Rename, pin, fork or delete" : "Pin or delete"}
            data-testid="session-more"
            onMouseDown={(event) => menu?.id === session.id && event.stopPropagation()}
            onClick={(event) => {
              if (menu?.id === session.id) return setMenu(null);
              const box = event.currentTarget.getBoundingClientRect();
              openMenu(session.id, box.right - MENU_W, box.bottom + 4, event.currentTarget);
            }}
          >
            <Icon name="more" small />
          </button>
        )}
        {Boolean(family?.forks) && (
          <button
            className="sfold"
            aria-label={`${family!.forks === 1 ? "The fork" : `The ${family!.forks} forks`} of ${title}`}
            aria-expanded={!folded.has(session.id)}
            title={folded.has(session.id) ? "Show its forks" : "Fold its forks away"}
            data-testid="session-forks"
            onClick={() => fold(session.id)}
          >
            <Icon name="chevron" small />
          </button>
        )}
        {problem?.id === session.id && (
          <div className="srow-err" role="alert">
            {problem.text}
          </div>
        )}
      </div>
    );
  };

  const fold = (id: string) => {
    const next = new Set(folded);
    if (!next.delete(id)) next.add(id);
    setFolded(next);
    keepFolded(next);
  };
  // a chat with its forks under it (docs/design/fork.md). Folded, the open one still shows, and
  // so does one that works, waits or has something new: nothing is missed
  const family = ({ head, forks }: Family<SessionSummary>) => {
    if (!forks.length) return row(head);
    const shut = folded.has(head.id);
    return (
      <div key={head.id} className="sfam" data-testid="session-family">
        {row(head, { forks: forks.length })}
        {forks.filter((s) => !shut || s.id === current || mark(s) !== "").map((s) => row(s, { fork: true }))}
      </div>
    );
  };

  const target = menu ? sessions.find((s) => s.id === menu.id) : null;
  const offer = target ? forkOffer(target, api) : null;

  return (
    <aside className="spane" data-testid="session-pane" aria-label="Sessions" {...part("sessions")}>
      <div className="spane-h">
        <button className="newc" onClick={() => open(null)} data-testid="new-chat" {...part("new-chat", "button", "button-primary")}>
          <Icon name="plus" small />
          <span>New chat</span>
        </button>
        <label className="srch">
          <Icon name="search" small />
          <input
            value={query}
            placeholder="Search sessions"
            aria-label="Search sessions"
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => e.key === "Escape" && setQuery("")}
          />
        </label>
      </div>
      <div className="spane-l" data-testid="recent">
        {list.error && <div className="none">{list.error.message}</div>}
        {!list.error && list.data && sessions.length === 0 && (
          <div className="none">{shown ? "No session matches." : "No sessions yet."}</div>
        )}
        {!shown && main && (
          <section className="sgroup" data-testid="session-group" data-group="Main">
            {row(main)}
          </section>
        )}
        {!shown && inbox.length > 0 && (
          <section className="sgroup" data-testid="session-group" data-group="Jobs">
            <h4>
              <Icon name="jobs" small />
              Jobs
              {newIn(inbox) > 0 && (
                <i className="sgnew" data-testid="inbox-unread">
                  {newIn(inbox)} new
                </i>
              )}
            </h4>
            {(allJobs ? inbox : inbox.slice(0, INBOX_SHOWN)).map((session) => row(session))}
            {inbox.length > INBOX_SHOWN && (
              <button className="smorejobs" onClick={() => setAllJobs(!allJobs)} data-testid="inbox-more">
                {allJobs ? "Fewer" : `${inbox.length - INBOX_SHOWN} more`}
              </button>
            )}
          </section>
        )}
        {!shown && made.length > 0 && (
          <section className="sgroup" data-testid="session-group" data-group="Gary">
            <h4>
              <Icon name="lead" small />
              {agentOf(agents, "gary").name}
              {newIn(made) > 0 && (
                <i className="sgnew" data-testid="made-unread">
                  {newIn(made)} new
                </i>
              )}
            </h4>
            {(allMade ? made : made.slice(0, INBOX_SHOWN)).map((session) => row(session))}
            {made.length > INBOX_SHOWN && (
              <button className="smorejobs" onClick={() => setAllMade((all) => !all)} data-testid="made-more">
                {allMade ? "Fewer" : `${made.length - INBOX_SHOWN} more`}
              </button>
            )}
          </section>
        )}
        {shown
          ? sessions.map((session) => row(session))
          : groupSessions(families([...own, ...pinnedHere])).map(({ group, sessions: runOf }, index) => (
              <section
                className="sgroup"
                key={`${index}-${group}`}
                data-testid="session-group"
                data-group={group}
              >
                <h4>
                  {group === "Pinned" && <Icon name="pin" small />}
                  {group}
                </h4>
                {runOf.map(family)}
              </section>
            ))}
      </div>
      {menu &&
        target &&
        createPortal(
          <div
            ref={menuRef}
            className="pop floating smenu"
            {...part("menu")}
            role="menu"
            aria-label={sessionTitle(target.title, target.id)}
            style={{ left: menu.x, top: menu.y, width: MENU_W }}
            data-testid="session-menu"
          >
            {canRename && (
              <button role="menuitem" onClick={() => startRename(target)} data-testid="session-rename-start">
                <Icon name="pen" small />
                Rename
              </button>
            )}
            {!target.orchestrator && !target.orchestrator_ref && (
              <button role="menuitem" onClick={() => void pin(target)} data-testid="session-pin">
                <Icon name="pin" small />
                {target.pinned ? "Unpin" : "Pin"}
              </button>
            )}
            {offer && (
              <button
                role="menuitem"
                onClick={() => void fork(target)}
                disabled={offer.why !== null || working === target.id}
                title={offer.why ?? "Go on in a new chat with a copy of this one. This chat stays as it is."}
                aria-describedby={offer.why ? "session-fork-why" : undefined}
                data-testid="session-fork"
              >
                <Icon name="fork" small />
                Fork
              </button>
            )}
            {offer?.why && (
              <div className="smenu-why" id="session-fork-why" data-testid="session-fork-why">
                {offer.why}
              </div>
            )}
            <button
              role="menuitem"
              className="danger"
              onClick={() => {
                setMenu(null);
                setProblem(null);
                setAsking(target.id);
              }}
              data-testid="session-delete"
            >
              <Icon name="trash" small />
              Delete
            </button>
          </div>,
          document.body,
        )}
    </aside>
  );
}
