/**
 * The window: background, the icon rail (or a bar at the bottom in a narrow window), the
 * command palette (Ctrl K), and the top bar every screen uses. The rail can be widened to show
 * a label beside each icon (the button at its bottom, kept in prefs). It only ever holds the
 * screens: each screen that needs a list (Chat's sessions) has its own.
 */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { GARY_PAGE_API, ORCHESTRATORS_API, THEMES_API, VOICE_API, type SessionSummary } from "../lib/api";
import { lastChat, parseRoute, routeOf, useGary, type Route } from "../lib/context";
import { markOf } from "../lib/marks";
import { useMade, type MadeState } from "../lib/made";
import { homeDestination, ofOrchestrator, orchestratorMark, useOrchestrators, waitingIn } from "../lib/orchestrators";
import { requestVoice } from "../lib/voice";
import { useCached } from "../lib/hooks";
import { useInFront } from "../lib/front";
import { cacheKey } from "../lib/cache";
import { usePref } from "../lib/prefs";
import { tookList, useThemeList, useThemeSync } from "../lib/themes";
import { leavePlain, lookClient, lookPage, lookShell, useLook } from "../lib/look";
import { DEFAULT_ID, usable } from "../lib/theme";
import { OWN_LOOK, themeName } from "../lib/themeLabel";
import { GaryAsks, GuardButton, Protected, VoiceOnAir } from "./Guard";
import { isJobSession, sessionTitle } from "../lib/strings";
import { ChatMark } from "./ChatMark";
import { DitherGlow } from "./Dither";
import { Icon } from "./Icons";
import { Quiff } from "./Quiff";
import type { QuiffState } from "../lib/quiff";
import { part } from "../lib/parts";

const RAIL: QuiffState[] = ["idle"];

export function Backdrop() {
  return (
    <>
      <div className="bg" {...part("backdrop")}>
        {/* a theme's background picture (lib/look.ts), under its veil; nothing without one */}
        <div className="bgpic" />
        <DitherGlow />
      </div>
      <div className="grain" {...part("backdrop")} />
    </>
  );
}

export function hostOf(url: string): string {
  try {
    const parsed = new URL(url);
    return parsed.port ? `${parsed.hostname}:${parsed.port}` : parsed.hostname;
  } catch {
    return url;
  }
}

export function uptime(seconds: number): string {
  if (seconds < 3600) return `${Math.max(1, Math.round(seconds / 60))}m`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h`;
  return `${Math.floor(seconds / 86400)}d`;
}

export interface Place {
  route: Route;
  icon: string;
  label: string;
}

/** The screens, in the order the rail and the bottom bar show them. Themes and Orchestrators only
 * from the API level that has them, and Orchestrators (`gary`: what it is called; below API 40
 * Gary's one page, under his name) not while the feature is off. */
export function places(api = THEMES_API, gary: string | null = null): Place[] {
  return [
    { route: { name: "home" }, icon: "home", label: "Home" },
    ...(gary && api >= GARY_PAGE_API
      ? [{ route: { name: api >= ORCHESTRATORS_API ? "orchestrators" : "gary" } as Route, icon: "lead", label: gary }]
      : []),
    { route: { name: "chat", id: lastChat() }, icon: "chat", label: "Chat" },
    { route: { name: "jobs" }, icon: "jobs", label: "Jobs" },
    { route: { name: "skills" }, icon: "skills", label: "Skills" },
    { route: { name: "learning" }, icon: "learning", label: "Learning" },
    { route: { name: "memory" }, icon: "memory", label: "Memory" },
    { route: { name: "artifacts" }, icon: "artifact", label: "Artifacts" },
    { route: { name: "vault" }, icon: "vault", label: "Vault" },
    { route: { name: "computer" }, icon: "computer", label: "Computer" },
    ...(api >= THEMES_API ? [{ route: { name: "themes" } as Route, icon: "themes", label: "Themes" }] : []),
    { route: { name: "settings" }, icon: "settings", label: "Settings" },
  ];
}

/** Ask the shell to open the command palette (the top bar's search button does). */
export function openPalette() {
  window.dispatchEvent(new Event("gary:palette"));
}

function RailButton({
  place,
  current,
  count,
  waits,
  mark,
  go,
  dot,
}: {
  place: Place;
  current: boolean;
  count?: number | null;
  /** The number is of sessions that wait on the owner: said in words, and it stands out. */
  waits?: boolean;
  /** Something there has not been seen (Orchestrators). */
  mark?: ReactNode;
  go: (r: Route) => void;
  dot?: "ok" | "err";
}) {
  const counted = count !== undefined && count !== null;
  const what = waits && counted ? `${count} ${count === 1 ? "session waits" : "sessions wait"} on you` : "";
  const tip = counted ? `${place.label} · ${what || count}` : place.label;
  return (
    <button
      className={`rb${current ? " act" : ""}`}
      {...part("nav-item")}
      aria-label={what ? `${place.label}, ${what}` : place.label}
      aria-current={current ? "page" : undefined}
      data-tip={tip}
      data-place={place.route.name}
      onClick={() => go(place.route)}
    >
      <Icon name={place.icon} />
      <span className="rl" aria-hidden="true">
        {place.label}
      </span>
      {count !== undefined && count !== null && (
        <em className={`rc mono${waits ? " waits" : ""}`} aria-hidden="true" data-testid={waits ? "gary-waits" : undefined}>
          {count}
        </em>
      )}
      {mark}
      {dot && <i className={dot === "ok" ? "okd" : "errd"} />}
    </button>
  );
}

const LEADS = ["orchestrators", "gary"];
/** Orchestrators, or Gary's one page below API 40. */
const isLead = (place: Place) => LEADS.includes(place.route.name);

/** The screens with Orchestrators among them, how many of their sessions wait on the owner, and
 * the mark of the screen itself (one works, or wrote something not seen yet). */
function useGaryPlace(route: Route): { all: Place[]; waits: number; mainMark: ReactNode } {
  const { client, health, version } = useGary();
  const front = useInFront();
  const api = health.api ?? 1;
  const several = api >= ORCHESTRATORS_API;
  const orchestrators = useOrchestrators(client, api, 12_000, version);
  const made: MadeState = useMade(client, api, several ? 0 : 12_000, version);
  if (several) {
    const { list, off } = orchestrators;
    // the one whose conversation is open here is seen
    const seen = front && route.name === "orchestrators" && !route.session ? route.id : null;
    const marks = list.map((one) => orchestratorMark(one, one.id === seen));
    const mark = (["waits", "error", "new", "run"] as const).find((state) => marks.includes(state));
    return { all: places(api, off ? null : "Orchestrators"), waits: waitingIn(list), mainMark: mark ? <ChatMark mark={mark} /> : null };
  }
  const all = places(api, made.hidden ? null : (made.main?.title || "Gary"));
  const open = route.name === "gary" && !route.id;
  const mark = made.main ? markOf(made.main, open && front) : "";
  return {
    all,
    waits: made.waiting.length,
    mainMark: mark && mark !== "job" ? <ChatMark mark={mark} waitingOn={made.main?.waiting_on} /> : null,
  };
}

function Rail({
  route,
  go,
  open,
  setOpen,
}: {
  route: Route;
  go: (r: Route) => void;
  open: boolean;
  setOpen: (open: boolean) => void;
}) {
  const { client, status, online } = useGary();
  const memory = useCached(
    status?.memory ? cacheKey(client, "memory:stats:") : null,
    () => (status?.memory ? client.memoryStats() : Promise.resolve(null)),
    [client, status?.memory],
    120_000,
    { persist: true },
  );
  const { all, waits, mainMark } = useGaryPlace(route);
  const settings = all[all.length - 1];
  const counts: Record<string, number | null | undefined> = {
    gary: waits || null,
    orchestrators: waits || null,
    jobs: status?.jobs,
    skills: status?.skills,
    memory: memory.data?.total,
    artifacts: status?.artifacts,
  };
  return (
    <nav className={`rail${open ? " open" : ""}`} aria-label="Screens" data-testid="rail" {...part("nav")}>
      <div className="rtop">
        <div className="rlogo">
        <button
          className="app-sq rgary"
          aria-label="Gary"
          data-tip="Gary"
          onClick={() => go({ name: "home" })}
        >
          {/* Idles (breathes, blinks) while Gary is up with nothing to do; still when it works or is away. */}
          {/* on its own, with no tile behind it; the compact figure fits the narrow rail */}
          <Quiff
            state="idle"
            size="compact"
            scale={3}
            whole
            still={!online || Boolean(status?.running_turns.length)}
            states={RAIL}
            title="Gary"
          />
        </button>
          <b className="rname" aria-hidden="true">
            Gary
          </b>
        </div>
        <div className="rsep" />
        {all.slice(0, -1).map((place) => (
          <RailButton
            key={place.label}
            place={place}
            current={route.name === place.route.name}
            count={counts[place.route.name]}
            waits={isLead(place)}
            mark={isLead(place) && !waits ? mainMark : undefined}
            go={go}
          />
        ))}
      </div>
      <div className="rbot">
        <RailButton
          place={settings}
          current={route.name === "settings"}
          go={go}
          dot={online ? "ok" : "err"}
        />
        <button
          className="rb rtoggle"
          aria-label={open ? "Collapse sidebar" : "Expand sidebar"}
          aria-expanded={open}
          data-tip={open ? undefined : "Expand sidebar"}
          onClick={() => setOpen(!open)}
          data-testid="rail-toggle"
        >
          <Icon name="expand" />
          <span className="rl" aria-hidden="true">
            Collapse
          </span>
        </button>
      </div>
    </nav>
  );
}

/** A narrow window or a phone: the rail becomes a bar at the bottom. */
function TabBar({ route, go }: { route: Route; go: (r: Route) => void }) {
  const { all, waits, mainMark } = useGaryPlace(route);
  return (
    <nav className={`tabbar glass${all.some((place) => place.route.name === "orchestrators") ? " long" : ""}`} aria-label="Screens" data-testid="tabbar" {...part("tabbar")}>
      {all.map((place) => (
        <button
          key={place.label}
          className={route.name === place.route.name ? "on" : ""}
          {...part("nav-item")}
          aria-current={route.name === place.route.name ? "page" : undefined}
          onClick={() => go(place.route)}
        >
          <Icon name={place.icon} small />
          <span>{place.label}</span>
          {isLead(place) &&
            (waits ? (
              <em className="tbn" aria-label={`${waits} waiting on you`}>
                {waits}
              </em>
            ) : (
              mainMark
            ))}
        </button>
      ))}
    </nav>
  );
}

interface Choice {
  key: string;
  icon: string;
  label: string;
  hint?: string;
  route: Route;
  /** The mark of a session (lib/marks.ts). */
  mark?: ReactNode;
  /** Done as well as going to the route (voice mode, inside the key press or click). */
  act?: () => void;
}

/** Ctrl K: jump to a screen or a session by typing. */
function Palette({
  go,
  onClose,
}: {
  go: (r: Route) => void;
  onClose: () => void;
}) {
  const { client, health, version } = useGary();
  const api = health.api ?? 1;
  const several = api >= ORCHESTRATORS_API;
  const alone = useMade(client, api, 0, version).hidden;
  const known = useOrchestrators(client, api, 0, version);
  const { list: orchestrators, off } = known;
  const [homeTo] = usePref("homeTo");
  const toId = several ? homeDestination(known, homeTo)?.id : undefined;
  const hidden = several ? off : alone;
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<SessionSummary[] | null>(null);
  const [at, setAt] = useState(0);
  const box = useRef<HTMLInputElement>(null);

  useEffect(() => box.current?.focus(), []);
  useEffect(() => {
    const q = query.trim();
    const timer = window.setTimeout(
      () => {
        client.sessions(8, q || undefined).then(
          (r) => setFound(r.sessions),
          () => setFound([]),
        );
      },
      q ? 160 : 0,
    );
    return () => window.clearTimeout(timer);
  }, [query, client]);

  const choices = useMemo<Choice[]>(() => {
    const q = query.trim().toLowerCase();
    const screens: Choice[] = places(health.api, hidden ? null : several ? "Orchestrators" : "Gary").map((place) => ({
      key: `screen:${place.label}`,
      icon: place.icon,
      label: place.label,
      hint: "screen",
      route: place.route,
    }));
    const after = screens.findIndex((choice) => choice.route.name === "chat") + 1;
    screens.splice(after, 0, {
      key: "new",
      icon: "plus",
      label: "New chat",
      hint: "chat",
      route: { name: "chat", id: null },
    });
    if ((health.api ?? 1) >= VOICE_API) {
      // in the open chat; from elsewhere, where Home sends
      const there: Route = toId ? { name: "orchestrators", id: toId } : { name: "chat", id: null };
      const here = parseRoute(window.location.hash);
      screens.splice(after + 1, 0, {
        key: "voice",
        icon: "mic",
        label: "Talk with Gary",
        hint: "voice mode",
        route: here.name === "chat" || here.name === "gary" || (here.name === "orchestrators" && here.id) ? here : there,
        act: () => requestVoice(client),
      });
    }
    // each orchestrator by its name; a search finds their sessions, which say whose they are
    const leads: Choice[] = orchestrators.map((one) => ({
      key: `orchestrator:${one.id}`,
      icon: "lead",
      label: one.name,
      hint: "orchestrator",
      route: { name: "orchestrators", id: one.id },
      mark: one.unread ? <ChatMark mark={one.unread_error ? "error" : "new"} /> : null,
    }));
    const listed = (found ?? []).filter((session) => !several || !(session.orchestrator || (!q && ofOrchestrator(session))));
    const sessions: Choice[] = listed.map((session) => ({
      key: `session:${session.id}`,
      icon: isJobSession(session.title, session.job) ? "jobs" : "chat",
      label: sessionTitle(session.title, session.id),
      hint: session.orchestrator_ref ? session.orchestrator_ref.name : session.snippet ? session.snippet.replace(/[[\]]/g, "") : undefined,
      route: routeOf(session),
      mark: markOf(session) && markOf(session) !== "job" ? (
        <ChatMark mark={markOf(session)} waitingOn={session.waiting_on} />
      ) : null,
    }));
    return [
      ...[...screens, ...leads].filter(
        (choice) => !q || choice.label.toLowerCase().includes(q),
      ),
      ...sessions,
    ];
  }, [query, found, health.api, client, hidden, several, orchestrators, toId]);

  useEffect(() => setAt(0), [query]);

  const pick = (choice: Choice | undefined) => {
    if (!choice) return;
    onClose();
    go(choice.route);
    choice.act?.();
  };

  return (
    <div className="palette-wrap" onMouseDown={onClose} data-testid="palette">
      <div
        className="palette glass"
        {...part("palette")}
        onMouseDown={(e) => e.stopPropagation()}
        role="dialog"
        aria-label="Go to"
      >
        <label className="srch">
          <Icon name="search" small />
          <input
            ref={box}
            value={query}
            placeholder="Go to a screen or a session, or start a chat"
            aria-label="Go to"
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") onClose();
              else if (e.key === "ArrowDown") {
                e.preventDefault();
                setAt((i) => Math.min(i + 1, choices.length - 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setAt((i) => Math.max(i - 1, 0));
              } else if (e.key === "Enter") pick(choices[at]);
            }}
          />
          <kbd>Esc</kbd>
        </label>
        <div className="plist">
          {choices.length === 0 && <div className="none">Nothing matches.</div>}
          {choices.map((choice, index) => (
            <button
              key={choice.key}
              className={index === at ? "on" : ""}
              onMouseEnter={() => setAt(index)}
              onClick={() => pick(choice)}
            >
              <Icon name={choice.icon} small />
              <span>{choice.label}</span>
              {choice.mark}
              {choice.hint && <em>{choice.hint}</em>}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

export function TopBar({
  crumbs,
  children,
}: {
  crumbs: ReactNode;
  children?: ReactNode;
}) {
  const { connection, online } = useGary();
  const mac = navigator.platform.toLowerCase().includes("mac");
  return (
    <div className="top" {...part("topbar")}>
      <div className="crumbs">{crumbs}</div>
      <div className="tright">
        {children}
        <div
          className="pill"
          {...part("server")}
          title={online ? "Connected" : "Gary does not answer"}
          data-testid="server-pill"
        >
          <Icon name="server" small />
          {hostOf(connection.url)}
          <i className={online ? "okd" : "errd"} />
        </div>
        <button
          {...part("button", "button-icon")} className="tb"
          aria-label="Go to"
          title={`Go to a screen or a session (${mac ? "⌘K" : "Ctrl K"})`}
          onClick={openPalette}
        >
          <Icon name="search" small />
        </button>
      </div>
    </div>
  );
}

/**
 * The way back (Ctrl Shift 0, or `?plain` in the address): this window wears Gary's own look.
 * A bar in the protected zone says so, and makes it Gary's choice or wears the theme again.
 */
function WayBackBar() {
  const { client } = useGary();
  const { plain } = useLook();
  const list = useThemeList();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!plain) return null;
  const active = list.data?.themes.find((t) => t.id === list.data?.active);
  // a theme is shown as a theme (its name in quotes, with its id), never in words that read as
  // Gary's own look
  // (one that cannot be worn, a problem or a name that passes for Gary, is not offered again)
  const theme = active && active.id !== DEFAULT_ID && usable(active) ? active : null;
  const name = theme ? themeName(usable(theme)?.name) : null;
  const useOwn = async () => {
    setBusy(true);
    try {
      const next = await client.useTheme(DEFAULT_ID);
      leavePlain(next);
      tookList(client, next);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Protected place="top">
      <div className="thm-bar glass" role="status" data-testid="way-back" data-ink-card>
        <Icon name="shield" small />
        <span>
          {name ? (
            <>
              {OWN_LOOK} in this window. The theme <b data-testid="way-back-theme">{name}</b>{" "}
              <span className="mono" data-testid="way-back-id">({theme?.id})</span> is still the theme on Gary.
            </>
          ) : (
            `${OWN_LOOK} in this window.`
          )}
          {error && <em className="err"> {error}</em>}
        </span>
        {name && (
          <button className="ab sm use" onClick={() => void useOwn()} disabled={busy} data-testid="way-back-keep">
            Use Gary's own
          </button>
        )}
        {name ? (
          // wears the theme (and its stylesheet) again: checked like an approval
          <GuardButton className="ab sm" onClick={() => leavePlain(list.data)} testId="way-back-undo">
            Wear the theme again
          </GuardButton>
        ) : (
          <button className="ab sm" onClick={() => leavePlain(list.data)} data-testid="way-back-undo">
            Done
          </button>
        )}
      </div>
    </Protected>
  );
}

/**
 * A phone's keyboard. Safari on the iPhone keeps the page's height when the keyboard opens and
 * lays it over the page's bottom: `--kb` says how much it covers, and a narrow window shrinks by
 * that so the composer sits right above the keys. Chrome on Android makes the page itself
 * shorter (`interactive-widget` in index.html). Either way `data-keyboard` goes on the page while
 * a keyboard is up, and the bottom bar gives way. In the desktop app neither ever happens.
 */
function useKeyboard() {
  useEffect(() => {
    const view = window.visualViewport;
    if (!view) return;
    const root = document.documentElement;
    let width = window.innerWidth;
    let tallest = window.innerHeight;
    const fit = () => {
      if (window.innerWidth !== width) {
        // turned: start over
        width = window.innerWidth;
        tallest = window.innerHeight;
      }
      tallest = Math.max(tallest, window.innerHeight);
      // zooming in also makes the visible part smaller; that is not a keyboard
      const covered = view.scale > 1.01 ? 0 : window.innerHeight - view.height;
      const typing = document.activeElement?.matches("textarea, input:not([type=file]), [contenteditable]") ?? false;
      const up = typing && (covered > 80 || tallest - window.innerHeight > 120);
      root.style.setProperty("--kb", up && covered > 80 ? `${Math.round(covered)}px` : "0px");
      root.toggleAttribute("data-keyboard", up);
      // the page never scrolls as a whole (each screen scrolls inside itself), but Safari can
      // leave it pushed up after the keyboard: then a chat looked empty until a tap moved it back
      if ((!up || covered > 80) && window.scrollY) window.scrollTo(0, 0);
    };
    view.addEventListener("resize", fit);
    window.addEventListener("resize", fit);
    document.addEventListener("focusin", fit);
    document.addEventListener("focusout", fit);
    return () => {
      view.removeEventListener("resize", fit);
      window.removeEventListener("resize", fit);
      document.removeEventListener("focusin", fit);
      document.removeEventListener("focusout", fit);
      root.style.removeProperty("--kb");
      root.removeAttribute("data-keyboard");
    };
  }, []);
}

export function Shell({
  route,
  go,
  children,
}: {
  route: Route;
  go: (r: Route) => void;
  children: ReactNode;
}) {
  const [palette, setPalette] = useState(false);
  const [railOpen, setRailOpen] = usePref("railOpen");
  const close = useCallback(() => setPalette(false), []);
  const { client } = useGary();
  useKeyboard();
  useThemeSync();
  // a theme's stylesheet applies inside the Shell only, and not on Settings and the Vault: set
  // before the page is painted (lib/look.ts)
  useLayoutEffect(() => {
    lookShell(true);
    return () => lookShell(false);
  }, []);
  useLayoutEffect(() => lookPage(route.name), [route.name]);
  useEffect(() => {
    lookClient(client);
    return () => lookClient(null);
  }, [client]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPalette((open) => !open);
      }
    };
    const onAsk = () => setPalette(true);
    window.addEventListener("keydown", onKey);
    window.addEventListener("gary:palette", onAsk);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("gary:palette", onAsk);
    };
  }, []);

  return (
    <div className={`win${railOpen ? " rail-open" : ""}`} {...part("window")}>
      <Backdrop />
      <Rail route={route} go={go} open={railOpen} setOpen={setRailOpen} />
      <main className="main" data-part={`screen screen-${route.name}${route.name === "orchestrators" ? " screen-gary" : ""}`}>
        {children}
      </main>
      <TabBar route={route} go={go} />
      {palette && <Palette go={go} onClose={close} />}
      <WayBackBar />
      <VoiceOnAir />
      <GaryAsks />
    </div>
  );
}
