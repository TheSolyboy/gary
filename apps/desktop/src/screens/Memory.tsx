/**
 * Memory: the bank as a floating 3D nebula (or the flat map of the terminal's /memory-view
 * where WebGL is missing), with search, filters, a detail panel, stats, and editing or deleting
 * one memory.
 */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { ConstellationHandle } from "../components/Constellation";
import { MemoryView, useMotion, useViewPreference, webglWorks } from "../components/MemoryView";
import { askGary } from "../components/Guard";
import { Icon, Spinner } from "../components/Icons";
import { TopBar } from "../components/Shell";
import { BankPicker } from "../components/Pickers";
import { useAgents } from "../lib/agents";
import { useBanks } from "../lib/memoryBank";
import {
  ApiError,
  GRAPH_ALL_API,
  LINK_TYPES,
  MEMORY_EDIT_API,
  MEMORY_KINDS,
  type Memory,
  type MemoryGraph,
  type MemoryKind,
} from "../lib/api";
import { lastChat, openSettings, useGary, type Route } from "../lib/context";
import {
  TYPE_ORDER,
  constellation,
  linkCount,
  linksByType,
  memoryCss,
  type Constellation as Scene,
} from "../lib/graph";
import { cacheKey, invalidate } from "../lib/cache";
import {
  GRAPH_ALL_API_NOTE,
  changeKept,
  hotGraph,
  loadGraph,
  type GraphAsk,
} from "../lib/graphStore";
import { chooseView } from "../lib/graph3d";
import { useCached, useLoad } from "../lib/hooks";
import {
  canChange,
  changesOf,
  kindLabel,
  memoryDate,
  oneLine,
  sessionOfTags,
  splitFact,
} from "../lib/memory";
import { compactNumber, sessionTitle } from "../lib/strings";
import { part } from "../lib/parts";

type Kind = "all" | MemoryKind;

export function MemoryScreen({
  session: routeSession,
  go,
}: {
  session: string | null;
  go: (r: Route) => void;
}) {
  const { client, health, status } = useGary();
  const canEdit = (health.api ?? 1) >= MEMORY_EDIT_API;
  const agents = useAgents(client, health.api ?? 1);
  const { banks, bank, chosen, choose: chooseBank } = useBanks(client, health.api ?? 1, status?.memory !== false);
  const [kind, setKind] = useState<Kind>("all");
  const [session, setSession] = useState<string | null>(routeSession);
  const [query, setQuery] = useState("");
  // every memory of the bank (API 13; the newest 5000 from an older Gary), kept in memory and
  // IndexedDB with Gary's ETag (lib/graphStore.ts)
  const api = health.api ?? 1;
  const ask: GraphAsk = useMemo(
    () => ({ bank, type: kind === "all" ? null : kind, session, limit: "all" }),
    [bank, kind, session],
  );
  const [graph, setGraph] = useState<MemoryGraph | null>(() => hotGraph(client, ask)?.graph ?? null);
  // true while the picture shown is a kept one being checked; a changed answer then
  // replaces it calmly (no unfolding, the camera stays)
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<{ message: string; reason?: string } | null>(null);
  const [loading, setLoading] = useState(() => !hotGraph(client, ask));
  const [matches, setMatches] = useState<{ q: string; items: Memory[]; total: number } | null>(
    null,
  );
  const [searching, setSearching] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [loose, setLoose] = useState<Memory | null>(null); // a match that is not in the picture
  const [edited, setEdited] = useState<Map<string, Memory>>(new Map());
  const [gone, setGone] = useState<Set<string>>(new Set());
  const [version, setVersion] = useState(0);
  const view = useRef<ConstellationHandle>(null);
  const searchBox = useRef<HTMLInputElement>(null);
  const motion = useMotion();
  const [preference, choose] = useViewPreference();
  const [failed, setFailed] = useState(false);
  const webgl = useMemo(() => webglWorks(), []);
  const picture = chooseView(webgl, preference, failed);

  useEffect(() => setSession(routeSession), [routeSession]);

  const offered = session ?? routeSession ?? lastChat();
  const sessionInfo = useLoad(
    () => (offered ? client.session(offered).catch(() => null) : Promise.resolve(null)),
    [client, offered],
  );

  // the picture: every memory with the filters, and their links. What was kept for the same
  // filters comes first (memory, then IndexedDB), then Gary's answer when it changed.
  useEffect(() => {
    const abort = new AbortController();
    const hot = hotGraph(client, ask);
    let shown = Boolean(hot);
    if (hot) {
      setGraph(hot.graph);
      setError(null);
      setLoading(false);
      setRefreshing(true);
    } else {
      setRefreshing(false);
      setLoading(true);
    }
    loadGraph(
      client,
      api,
      ask,
      (tagged, fresh) => {
        setGraph(tagged.graph);
        setError(null);
        // a kept picture that changed is swapped in calmly
        setRefreshing(shown || !fresh);
        shown = true;
        if (!fresh) setLoading(true);
      },
      abort.signal,
    ).then(
      () => {
        if (!abort.signal.aborted) setLoading(false);
      },
      (caught) => {
        if ((caught as ApiError).kind === "aborted" || abort.signal.aborted) return;
        setLoading(false);
        // a kept picture stays when a refresh fails
        if (shown) return;
        const message = caught instanceof ApiError ? caught.message : String(caught);
        setError({
          message,
          reason: caught instanceof ApiError ? String(caught.status) : undefined,
        });
        setGraph(null);
      },
    );
    return () => abort.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, ask, api, version]);

  // another bank is another picture: nothing chosen, edited or searched carries over
  useEffect(() => {
    setSelectedId(null);
    setLoose(null);
    setEdited(new Map());
    setGone(new Set());
    setQuery("");
  }, [bank]);

  const scene: Scene | null = useMemo(() => {
    if (!graph) return null;
    // no edits here: the scene made for this graph before (kept by graph.ts)
    if (!edited.size) return constellation(graph);
    const merged = graph.nodes.map((node) => {
      const change = edited.get(node.id);
      return change ? { ...node, ...change, links: node.links } : node;
    });
    return constellation({ ...graph, nodes: merged });
  }, [graph, edited]);

  const hidden = useMemo(() => {
    const out = new Set<number>();
    if (scene)
      for (const id of gone) {
        const index = scene.index.get(id);
        if (index !== undefined) out.add(index);
      }
    return out;
  }, [scene, gone]);

  // search: the same filters, asked of the whole bank, without the links
  useEffect(() => {
    const q = query.trim();
    if (!q) {
      setMatches(null);
      setSearching(false);
      return;
    }
    setSearching(true);
    const abort = new AbortController();
    const timer = window.setTimeout(() => {
      client
        .memoryGraph(
          { bank, type: kind === "all" ? null : kind, session, q, limit: 1000 },
          false,
          abort.signal,
        )
        .then(
          (data) => {
            setMatches({ q, items: data.nodes, total: data.total });
            setSearching(false);
          },
          () => setSearching(false),
        );
    }, 250);
    return () => {
      abort.abort();
      window.clearTimeout(timer);
    };
  }, [client, bank, query, kind, session]);

  const matched = useMemo(() => {
    if (!matches || !scene) return null;
    const out = new Set<number>();
    for (const item of matches.items) {
      const index = scene.index.get(item.id);
      if (index !== undefined && !gone.has(item.id)) out.add(index);
    }
    return out;
  }, [matches, scene, gone]);

  const selectedIndex = selectedId && scene ? (scene.index.get(selectedId) ?? -1) : -1;
  const selected: Memory | null =
    selectedIndex >= 0 && scene
      ? scene.graph.nodes[selectedIndex]
      : loose && loose.id === selectedId
        ? { ...loose, ...edited.get(loose.id) }
        : null;

  const open = useCallback(
    (memory: Memory | null, glide = false) => {
      if (!memory) {
        setSelectedId(null);
        setLoose(null);
        return;
      }
      setSelectedId(memory.id);
      const index = scene?.index.get(memory.id);
      setLoose(index === undefined ? memory : null);
      if (glide && index !== undefined) view.current?.focus(index);
    },
    [scene],
  );

  // a new search shows its matches instead of the memory that was open
  useEffect(() => {
    if (query.trim()) {
      setSelectedId(null);
      setLoose(null);
    }
  }, [query]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const typing = ["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName ?? "");
      if (event.key === "/" && !typing) {
        event.preventDefault();
        searchBox.current?.focus();
      }
      if (event.key === "Escape" && !typing) {
        setSelectedId(null);
        setLoose(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // on a phone an open memory is a sheet over the picture's lower half: the picture is told how
  // much of it is left, so the memory is in the middle of what can be seen and not behind the sheet
  const stageBox = useRef<HTMLDivElement>(null);
  const sideBox = useRef<HTMLElement>(null);
  const [covered, setCovered] = useState(0);
  useLayoutEffect(() => {
    const side = sideBox.current;
    const box = stageBox.current;
    if (!side || !box) return;
    const measure = () => {
      const over = window.getComputedStyle(side).position === "fixed";
      const a = box.getBoundingClientRect();
      setCovered(over ? Math.min(Math.max(0, Math.round(a.bottom - side.getBoundingClientRect().top)), Math.round(a.height * 0.7)) : 0);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(side);
    observer.observe(box);
    return () => observer.disconnect();
  }, [selectedId, scene === null]);

  const shownCount = scene ? scene.graph.nodes.length - hidden.size : 0;
  const linkTotal = scene ? scene.graph.edges.length : 0;
  const memoryOff = status?.memory === false || error?.reason === "503";

  return (
    <>
      <TopBar
        crumbs={
          <>
            <b>Memory</b>
            {(graph || banks.length > 0) && <span className="sl">/</span>}
            {banks.length > 0 ? (
              <BankPicker
                banks={banks}
                chosen={chosen}
                agents={agents}
                onPick={chooseBank}
                onManage={() => openSettings(go, "agents")}
              />
            ) : (
              graph && <span className="mut mono">{graph.bank}</span>
            )}
          </>
        }
      />
      <div className="mgrid">
        <section className="mcol">
          <div className="mtools">
            <label className="srch msrch">
              <Icon name="search" small />
              <input
                ref={searchBox}
                value={query}
                placeholder="Search"
                aria-label="Search memories"
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Escape") setQuery("");
                  if (e.key === "Enter" && matches?.items[0]) open(matches.items[0], true);
                }}
              />
              {searching ? <Spinner /> : <kbd>/</kbd>}
            </label>
            <div className="seg" role="tablist" aria-label="Type">
              {(["all", ...MEMORY_KINDS] as Kind[]).map((k) => (
                <button
                  key={k}
                  role="tab"
                  aria-selected={kind === k}
                  className={kind === k ? "on" : ""}
                  onClick={() => setKind(k)}
                >
                  {k === "all" ? "All" : k[0].toUpperCase() + k.slice(1)}
                </button>
              ))}
            </div>
            <button
              className={`fchip${session ? " on" : ""}`}
              disabled={!offered}
              data-testid="session-filter"
              title={
                offered
                  ? `Only memories saved from ${sessionInfo.data ? sessionTitle(sessionInfo.data.title, offered) : offered}`
                  : "Open a chat first: this filters to the chat you opened last"
              }
              onClick={() => setSession(session ? null : offered)}
            >
              <Icon name="chat" small />
              {session
                ? sessionInfo.data
                  ? sessionTitle(sessionInfo.data.title, session)
                  : "This session"
                : "This session"}
              {session && <Icon name="x" small />}
            </button>
          </div>

          <div {...part("card")} className="mstage glass" ref={stageBox}>
            {scene && scene.graph.nodes.length > 0 && (
              <MemoryView
                ref={view}
                kind={picture.kind}
                motion={motion}
                onFail={() => setFailed(true)}
                scene={scene}
                selected={selectedIndex}
                matched={matched}
                hidden={hidden}
                resetKey={`${kind}|${session}|${version}`}
                calm={refreshing}
                covered={covered}
                onSelect={(index) => open(index >= 0 ? scene.graph.nodes[index] : null)}
              />
            )}
            {loading && !scene && (
              <div className="mnote">
                <Spinner /> Reading the memory…
              </div>
            )}
            {error && (
              <div className="mnote err" data-testid="memory-error">
                <Icon name={memoryOff ? "memory" : "x"} />
                <div>
                  <b>{memoryOff ? "Memory is not available" : "Could not read the memory"}</b>
                  <span>{error.message}</span>
                </div>
              </div>
            )}
            {scene && scene.graph.nodes.length === 0 && !loading && (
              <div className="mnote">
                <Icon name="memory" />
                <div>
                  <b>No memories here</b>
                  <span>
                    {session || kind !== "all"
                      ? "Nothing matches these filters."
                      : "Nothing has been saved to this bank yet."}
                  </span>
                </div>
              </div>
            )}
            {scene && (
              <>
                <div className="mlegend" data-testid="memory-legend">
                  <b className="mono">{compactNumber(shownCount)}</b>
                  {graph && graph.total > scene.graph.nodes.length
                    ? ` of ${compactNumber(graph.total)} memories`
                    : " memories"}
                  <span className="sl">·</span>
                  <b className="mono">{compactNumber(linkTotal)}</b> links
                  {matched && (
                    <>
                      <span className="sl">·</span>
                      <b className="mono o">{matched.size}</b> match
                    </>
                  )}
                  {loading && <Spinner />}
                </div>
                <TypeKey scene={scene} hidden={hidden} />
                <div className="mzoom">
                  <button aria-label="Zoom in" onClick={() => view.current?.zoomBy(1.5)}>
                    <Icon name="plus" small />
                  </button>
                  <button aria-label="Zoom out" onClick={() => view.current?.zoomBy(1 / 1.5)}>
                    <Icon name="minus" small />
                  </button>
                  <button
                    aria-label="Reset view"
                    title="Reset view"
                    onClick={() => view.current?.reset()}
                  >
                    <Icon name="fit" small />
                  </button>
                  {webgl && !failed && (
                    <button
                      className="mview"
                      data-testid="memory-view-toggle"
                      aria-label={picture.kind === "3d" ? "Show the flat map" : "Show in 3D"}
                      title={picture.kind === "3d" ? "Show the flat map" : "Show in 3D"}
                      onClick={() => choose(picture.kind === "3d" ? "flat" : "3d")}
                    >
                      {picture.kind === "3d" ? "2D" : "3D"}
                    </button>
                  )}
                </div>
                {picture.reason && (
                  <div className="mflat" data-testid="memory-flat-note">
                    {picture.reason}
                    {failed && (
                      <button
                        type="button"
                        className="mflat-retry"
                        data-testid="memory-try-3d"
                        onClick={() => setFailed(false)}
                      >
                        Try 3D again
                      </button>
                    )}
                  </div>
                )}
                <div className="mhint">
                  {graph && graph.total > scene.graph.nodes.length && api < GRAPH_ALL_API && (
                    <span data-testid="memory-old-gary">{GRAPH_ALL_API_NOTE}</span>
                  )}
                  <span>
                    {picture.kind === "3d"
                      ? "Drag to turn · right-drag to move · scroll to zoom · click a memory"
                      : "Scroll to zoom · drag to move · click a memory"}
                  </span>
                </div>
              </>
            )}
          </div>
        </section>

        <section className="rcol mside" ref={sideBox}>
          {selected ? (
            <Detail
              key={selected.id}
              bank={bank}
              memory={selected}
              scene={selectedIndex >= 0 ? scene : null}
              index={selectedIndex}
              canEdit={canEdit}
              onOpen={(memory) => open(memory, true)}
              onClose={() => open(null)}
              back={matches ? matches.items.filter((item) => !gone.has(item.id)).length : null}
              onSession={(id) => go({ name: "chat", id })}
              onEdited={(memory) => setEdited((m) => new Map(m).set(memory.id, memory))}
              onDeleted={(id) => {
                setGone((g) => new Set(g).add(id));
                open(null);
                setMatches((m) => m && { ...m, items: m.items.filter((item) => item.id !== id) });
              }}
            />
          ) : matches ? (
            <Matches
              matches={matches}
              gone={gone}
              inView={(id) => scene?.index.has(id) ?? false}
              onOpen={(memory) => open(memory, true)}
            />
          ) : (
            <Stats onReload={() => setVersion((v) => v + 1)} graph={graph} bank={bank} />
          )}
        </section>
      </div>
    </>
  );
}

function Stats({
  graph,
  bank,
  onReload,
}: {
  graph: MemoryGraph | null;
  bank: string | null;
  onReload: () => void;
}) {
  const { client } = useGary();
  const keep = { persist: true };
  const stats = useCached(
    cacheKey(client, `memory:stats:${bank ?? ""}`),
    () => client.memoryStats(bank),
    [client, graph, bank],
    60_000,
    keep,
  );
  const entities = useCached(
    cacheKey(client, `memory:entities:${bank ?? ""}`),
    () => client.memoryEntities(8, bank),
    [client, bank],
    120_000,
    keep,
  );
  const data = stats.data;
  const max = data ? Math.max(1, ...Object.values(data.kinds)) : 1;
  return (
    <>
      <div {...part("card")} className="card glass" data-testid="memory-stats">
        <div className="ch">
          <b>Bank</b>
          <em className="mono">{data?.bank ?? "–"}</em>
        </div>
        <div className="big mono">
          {data ? compactNumber(data.total) : "–"}
          <small>memories</small>
        </div>
        <div className="kbars">
          {MEMORY_KINDS.map((k) => {
            const n = data?.kinds[k] ?? 0;
            return (
              <div className="kbar" key={k}>
                <span>{kindLabel(k)}</span>
                <div className="kdots" aria-hidden>
                  {Array.from({ length: 16 }, (_, i) => {
                    const on = n > 0 && i < Math.max(1, Math.round((n / max) * 16));
                    return (
                      <i
                        key={i}
                        className={on ? "on" : ""}
                        style={on ? { background: memoryCss(k) } : undefined}
                      />
                    );
                  })}
                </div>
                <b className="mono">{compactNumber(n)}</b>
              </div>
            );
          })}
        </div>
        <div className="kv">
          <span>Documents</span>
          <b className="mono">{data ? compactNumber(data.documents) : "–"}</b>
        </div>
        <div className="kv">
          <span>Waiting to consolidate</span>
          <b className="mono">{data ? compactNumber(data.pending_consolidation) : "–"}</b>
        </div>
        <div className="kv">
          <span>Links in view</span>
          <b className="mono">{graph ? compactNumber(graph.edges.length) : "–"}</b>
        </div>
        <div className="acts">
          <button {...part("button")} className="ab" onClick={onReload}>
            <Icon name="refresh" small />
            Reload
          </button>
        </div>
      </div>
      <div {...part("card")} className="card glass">
        <div className="ch">
          <b>Entities</b>
          <em>{entities.data ? `${compactNumber(entities.data.total)} known` : ""}</em>
        </div>
        {entities.data?.items.length ? (
          <div className="ents">
            {entities.data.items.map((e) => (
              <span key={e.id} className="ent">
                {e.name}
                <em className="mono">{e.mentions}</em>
              </span>
            ))}
          </div>
        ) : (
          <div className="none">{entities.error ? "Could not read them." : "None yet."}</div>
        )}
      </div>
      <div {...part("card")} className="card glass mtipcard">
        <div className="ch">
          <b>Reading the picture</b>
        </div>
        <p>
          Each light is a memory. Its colour says its type, and it fades as the memory gets older,
          the way recall weighs it. Memories about the same thing gather in a cluster; bigger ones
          have more links, and lines are the links that hold a cluster together.
          The newest memories beat brighter. Search lights up matches across the whole bank.
        </p>
      </div>
    </>
  );
}

function Matches({
  matches,
  gone,
  inView,
  onOpen,
}: {
  matches: { q: string; items: Memory[]; total: number };
  gone: Set<string>;
  inView: (id: string) => boolean;
  onOpen: (memory: Memory) => void;
}) {
  const items = matches.items.filter((item) => !gone.has(item.id));
  return (
    <div {...part("card")} className="card glass mlist" data-testid="memory-matches">
      <div className="ch">
        <b>Matches</b>
        <em className="o">
          {matches.total > items.length ? `${items.length} of ${matches.total}` : items.length}
        </em>
      </div>
      {items.length === 0 && <div className="none">Nothing matches "{matches.q}".</div>}
      {items.slice(0, 80).map((item) => (
        <button key={item.id} className="mrow" onClick={() => onOpen(item)}>
          <div className="mrow-h">
            <i className={`chip ${item.fact_type ?? ""}`}>{kindLabel(item.fact_type)}</i>
            <span>{memoryDate(item)}</span>
            {!inView(item.id) && <span className="mut">not in view</span>}
          </div>
          <p>
            <Highlight text={oneLine(splitFact(item.text).fact)} q={matches.q} />
          </p>
        </button>
      ))}
    </div>
  );
}

function Highlight({ text, q }: { text: string; q: string }) {
  const clipped = text.length > 220 ? `${text.slice(0, 218)}…` : text;
  const at = clipped.toLowerCase().indexOf(q.toLowerCase());
  if (!q || at < 0) return <>{clipped}</>;
  return (
    <>
      {clipped.slice(0, at)}
      <mark>{clipped.slice(at, at + q.length)}</mark>
      {clipped.slice(at + q.length)}
    </>
  );
}

function Detail({
  bank,
  memory: given,
  scene,
  index,
  canEdit,
  onOpen,
  onClose,
  back,
  onSession,
  onEdited,
  onDeleted,
}: {
  /** The bank the memory is in; null for Gary's own. */
  bank: string | null;
  back: number | null;
  memory: Memory;
  scene: Scene | null;
  index: number;
  canEdit: boolean;
  onOpen: (memory: Memory) => void;
  onClose: () => void;
  onSession: (id: string) => void;
  onEdited: (memory: Memory) => void;
  onDeleted: (id: string) => void;
}) {
  const { client } = useGary();
  // a memory from the compact graph has only its first words: read the whole of it
  const [full, setFull] = useState<Memory | null>(null);
  const [reading, setReading] = useState(Boolean(given.short));
  useEffect(() => {
    if (!given.short) return;
    let alive = true;
    client.memory(given.id, bank).then(
      (whole) => {
        if (alive) setFull({ ...given, ...whole, links: given.links, short: false });
      },
      () => {},
    ).finally(() => {
      if (alive) setReading(false);
    });
    return () => {
      alive = false;
    };
  }, [client, bank, given]);
  // after an edit here the memory given is whole again (and newer than what was read)
  const memory = given.short && full ? full : given;
  const [mode, setMode] = useState<"view" | "edit" | "delete">("view");
  const [draft, setDraft] = useState({
    text: memory.text,
    fact_type: memory.fact_type ?? "world",
    entities: memory.entities.join(", "),
  });
  const startEdit = () => {
    setDraft({
      text: memory.text,
      fact_type: memory.fact_type ?? "world",
      entities: memory.entities.join(", "),
    });
    setMode("edit");
  };
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const { fact, notes } = splitFact(memory.text);
  const session = sessionOfTags(memory.tags);
  const links = scene && index >= 0 ? linksByType(scene, index) : null;
  const changeable = canChange(memory);

  const save = async () => {
    const changes = changesOf(memory, draft);
    if (!changes) {
      setMode("view");
      return;
    }
    setBusy(true);
    setProblem(null);
    try {
      const updated = await client.editMemory(memory.id, changes, bank);
      const merged = { ...memory, ...updated, links: memory.links };
      remembered(client, merged, null);
      onEdited(merged);
      setMode("view");
    } catch (caught) {
      setProblem((caught as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    setBusy(true);
    setProblem(null);
    try {
      const yes = await askGary({
        title: "Delete this memory?",
        lines: [memory.text.length > 160 ? `${memory.text.slice(0, 160)}...` : memory.text, "Gary forgets it. The app cannot bring it back."],
        yes: "Delete",
        danger: true,
      });
      if (!yes) {
        setBusy(false);
        return;
      }
      await client.deleteMemory(memory.id, bank);
      remembered(client, null, memory.id);
      onDeleted(memory.id);
    } catch (caught) {
      setProblem((caught as Error).message);
      setBusy(false);
    }
  };

  return (
    <div {...part("card")} className="card glass mdetail" data-testid="memory-detail">
      <div className="ch">
        <span className="mdh">
          <i className={`chip ${memory.fact_type ?? ""}`}>{kindLabel(memory.fact_type)}</i>
          <em>{memoryDate(memory)}</em>
        </span>
        {back !== null ? (
          <button {...part("button")} className="ab back" onClick={onClose} data-testid="back-to-matches">
            <Icon name="chevron" small className="flip" />
            Matches <em className="mono">{back}</em>
          </button>
        ) : (
          <button {...part("button", "button-icon")} className="tb sm" aria-label="Close" onClick={onClose}>
            <Icon name="x" small />
          </button>
        )}
      </div>

      {mode === "edit" ? (
        <div className="medit" data-testid="memory-edit">
          <textarea
            value={draft.text}
            rows={6}
            aria-label="Memory text"
            onChange={(e) => setDraft({ ...draft, text: e.target.value })}
          />
          <div className="seg" role="tablist" aria-label="Type">
            {(["world", "experience"] as const).map((k) => (
              <button
                key={k}
                className={draft.fact_type === k ? "on" : ""}
                onClick={() => setDraft({ ...draft, fact_type: k })}
              >
                {kindLabel(k)}
              </button>
            ))}
          </div>
          <label className="field">
            <span className="hint">Entities, separated by commas</span>
            <div className="inp sans">
              <input
                value={draft.entities}
                aria-label="Entities"
                onChange={(e) => setDraft({ ...draft, entities: e.target.value })}
              />
            </div>
          </label>
          <p className="fine">
            Gary embeds the new text again and remakes the observations drawn from it.
          </p>
          <div className="acts">
            <button
              {...part("button", "button-primary")} className="gen sm"
              onClick={() => void save()}
              disabled={busy || !draft.text.trim()}
              data-testid="memory-save"
            >
              {busy ? <Spinner /> : <Icon name="check" small />}
              Save
            </button>
            <button {...part("button")} className="ab" onClick={() => setMode("view")} disabled={busy}>
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <>
          <p className="mtext" data-testid="memory-text">
            {fact}
          </p>
          {notes.map((note) => (
            <div className="kv" key={note.label}>
              <span>{note.label}</span>
              <b title={note.value}>{note.value}</b>
            </div>
          ))}
          {memory.context && !/^(n\/?a|none|null)$/i.test(memory.context.trim()) && (
            <div className="kv">
              <span>Context</span>
              <b title={memory.context}>{memory.context}</b>
            </div>
          )}
        </>
      )}

      {mode !== "edit" && (
        <>
          {memory.entities.length > 0 && (
            <div className="msec">
              <h4>Entities</h4>
              <div className="ents">
                {memory.entities.map((name) => (
                  <span className="ent" key={name}>
                    {name}
                  </span>
                ))}
              </div>
            </div>
          )}
          {memory.tags.length > 0 && (
            <div className="msec">
              <h4>Tags</h4>
              <div className="ents">
                {memory.tags.map((tag) => (
                  <span className="ent tag mono" key={tag}>
                    {tag}
                  </span>
                ))}
              </div>
            </div>
          )}
          {links && (
            <div className="msec" data-testid="memory-links">
              <h4>
                Links <em className="mono">{linkCount(memory)}</em>
              </h4>
              {LINK_TYPES.map((type) => {
                const others = links[type];
                const total = memory.links?.[type] ?? others.length;
                if (!total) return null;
                return (
                  <div className="ltype" key={type}>
                    <div className="lth">
                      <span>{type}</span>
                      <em className="mono">{total}</em>
                    </div>
                    {others.slice(0, 3).map((other) => {
                      const node = scene!.graph.nodes[other];
                      return (
                        <button
                          key={other}
                          className="lrow"
                          onClick={() => onOpen(node)}
                          title={node.text}
                        >
                          <i className="ldot" style={{ background: memoryCss(node.fact_type) }} />
                          <span>{oneLine(splitFact(node.text).fact)}</span>
                        </button>
                      );
                    })}
                  </div>
                );
              })}
              {linkCount(memory) === 0 && <div className="none">No links yet.</div>}
            </div>
          )}
          <div className="msec meta">
            {memory.proof_count ? (
              <div className="kv">
                <span>Seen</span>
                <b className="mono">{memory.proof_count}×</b>
              </div>
            ) : null}
            {session && (
              <div className="kv">
                <span>Session</span>
                <b>
                  <button className="linkish mono" onClick={() => onSession(session)}>
                    {session.slice(0, 12)}
                  </button>
                </b>
              </div>
            )}
            <div className="kv">
              <span>Id</span>
              <b className="mono dimc" title={memory.id}>
                {memory.id.slice(0, 18)}
              </b>
            </div>
          </div>
        </>
      )}

      {problem && (
        <div className="row-note err">
          <Icon name="x" small />
          {problem}
        </div>
      )}

      {mode === "delete" && (
        <div className="confirm" data-testid="memory-confirm">
          <b>Delete this memory?</b>
          <span>
            Gary and recall stop seeing it, and its links and observations go too. The memory
            engine keeps it in its archive.
          </span>
          <div className="acts">
            <button
              {...part("button", "button-danger")} className="ab danger solid"
              onClick={() => void remove()}
              disabled={busy}
              data-testid="memory-delete-confirm"
            >
              {busy ? <Spinner /> : <Icon name="trash" small />}
              Delete
            </button>
            <button {...part("button")} className="ab" onClick={() => setMode("view")} disabled={busy}>
              Keep it
            </button>
          </div>
        </div>
      )}

      {mode === "view" && (
        <div className="acts mfoot">
          {changeable && canEdit ? (
            <>
              <button
                {...part("button")} className="ab"
                onClick={startEdit}
                disabled={reading}
                data-testid="memory-edit-button"
              >
                <Icon name="pen" small />
                Edit
              </button>
              <button
                {...part("button", "button-danger")} className="ab danger"
                onClick={() => setMode("delete")}
                data-testid="memory-delete"
              >
                <Icon name="trash" small />
                Delete
              </button>
            </>
          ) : (
            <span className="fine">
              {changeable
                ? "Update gary serve to edit memories."
                : "Observations are drawn from other memories. Edit or delete those instead."}
            </span>
          )}
        </div>
      )}
    </div>
  );
}

/** What the colours mean: a swatch, the type and how many are drawn, then the age strip. */
function TypeKey({ scene, hidden }: { scene: Scene; hidden: Set<number> }) {
  const counts = new Map<string, number>();
  scene.graph.nodes.forEach((node, index) => {
    if (hidden.has(index)) return;
    const type = node.fact_type ?? "other";
    counts.set(type, (counts.get(type) ?? 0) + 1);
  });
  const known = TYPE_ORDER.filter((t) => counts.has(t));
  const other = [...counts.keys()].filter((t) => !(TYPE_ORDER as readonly string[]).includes(t));
  if (!known.length && !other.length) return null;
  return (
    <div
      className="mkey"
      data-testid="memory-key"
      title="A memory loses colour as it gets older, the way recall weighs it: full colour when new, faded after a year."
    >
      {[...known, ...other].map((type) => (
        <span className="mkey-row" key={type} data-type={type}>
          <i style={{ background: memoryCss(type) }} />
          {kindLabel(type)}
          <b className="mono">{compactNumber(counts.get(type) ?? 0)}</b>
        </span>
      ))}
      <span className="mkey-age" aria-label="New memories have full colour, old ones fade">
        new
        <i
          style={{
            background: `linear-gradient(90deg, ${memoryCss("experience", 1)}, ${memoryCss("experience", 0.55)}, ${memoryCss("experience", 0.1)})`,
          }}
        />
        old
      </span>
    </div>
  );
}

/**
 * After an edit or a delete: what the app kept of the memory is old now. Every kept picture
 * (memory and IndexedDB) gets the change, keeping its layout; the counts and lists load again.
 */
function remembered(client: { base: string }, edited: Memory | null, deleted: string | null) {
  void changeKept(client, edited, deleted);
  for (const name of ["stats", "entities", "series", "documents"]) invalidate(cacheKey(client, `memory:${name}:`));
}
