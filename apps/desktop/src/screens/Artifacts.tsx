/**
 * Artifacts: everything Gary made to keep (pages, SVGs, documents, code), newest first with the
 * pinned ones on top, searchable by title and content and filtered by kind and agent. A card
 * opens the full page (`#/artifacts/<id>`): the chat panel's viewer at full size, with rename,
 * pin, delete and a way back to the chat that made it.
 */

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ArtifactThumb, ArtifactViewer } from "../components/Artifact";
import { askGary } from "../components/Guard";
import { deleteAsk } from "../components/Artifact";
import { Icon, Spinner } from "../components/Icons";
import { TopBar } from "../components/Shell";
import { ARTIFACTS_API, type ArtifactSummary, type ConfigState } from "../lib/api";
import { agentOf, useAgents } from "../lib/agents";
import { ARTIFACTS_KEY, kindChip, kindIcon, splitPinned } from "../lib/artifacts";
import { cacheKey, invalidate, put } from "../lib/cache";
import { useGary, type Route } from "../lib/context";
import { useCached } from "../lib/hooks";
import { ago } from "../lib/strings";
import { OffBar } from "./Settings";
import { part } from "../lib/parts";
import { movesRow } from "../components/RowMenu";

const KINDS = ["", "html", "svg", "markdown", "code"] as const;
const MENU_W = 168;

export function Artifacts({ id, go }: { id: string | null; go: (route: Route) => void }) {
  const { health } = useGary();
  if ((health.api ?? 1) < ARTIFACTS_API) {
    return (
      <>
        <TopBar crumbs={<b>Artifacts</b>} />
        <section {...part("card")} className="glass vpanel">
          <p className="fine">This Gary is too old for artifacts. Update gary serve to use them.</p>
        </section>
      </>
    );
  }
  return id ? <ArtifactPage id={id} go={go} /> : <ArtifactList go={go} />;
}

function ArtifactPage({ id, go }: { id: string; go: (route: Route) => void }) {
  const [version, setVersion] = useState<number | null>(null);
  useEffect(() => setVersion(null), [id]);
  return (
    <>
      <TopBar
        crumbs={
          <>
            <button className="crumb-root linkish" onClick={() => go({ name: "artifacts" })} data-testid="artifacts-back">
              Artifacts
            </button>
            <span className="sl">/</span>
            <b className="mono">{id}</b>
          </>
        }
      />
      <section {...part("card")} className="glass art-page" data-testid="artifact-page">
        <ArtifactViewer
          id={id}
          version={version}
          onVersion={setVersion}
          go={go}
          full
          onChanged={(change) => {
            if (change === "deleted") go({ name: "artifacts" });
          }}
        />
      </section>
    </>
  );
}

function ArtifactList({ go }: { go: (route: Route) => void }) {
  const { client, health, touch, refreshStatus } = useGary();
  const agents = useAgents(client, health.api ?? 1);
  const [query, setQuery] = useState("");
  const [shown, setShown] = useState("");
  const [kind, setKind] = useState<string>("");
  const [agent, setAgent] = useState<string>("");
  const [menu, setMenu] = useState<{ id: string; x: number; y: number; row: Element } | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => setShown(query.trim()), 200);
    return () => window.clearTimeout(timer);
  }, [query]);

  const plain = !shown && !kind && !agent;
  const list = useCached(
    cacheKey(client, `${ARTIFACTS_KEY}list:${shown}|${kind}|${agent}`),
    () => client.artifacts({ q: shown, kind, agent }),
    [client, shown, kind, agent],
    30_000,
    { persist: plain, group: plain ? undefined : "artifact-search", max: 8 },
  );
  const configKey = cacheKey(client, "config");
  const config = useCached<ConfigState>(configKey, () => client.config(), [client], undefined, { persist: true });
  const off = config.data?.artifacts?.enabled === false;

  // the menu closes on a click outside it, on Escape, and when the page scrolls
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
    document.addEventListener("scroll", close, true);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
      document.removeEventListener("scroll", close, true);
    };
  }, [menu]);

  const items = list.data?.artifacts ?? [];
  const { pinned, rest } = splitPinned(items);
  const target = menu ? items.find((a) => a.id === menu.id) : undefined;

  const changed = () => {
    invalidate(cacheKey(client, ARTIFACTS_KEY));
    void refreshStatus();
    touch();
  };
  const pin = async (artifact: ArtifactSummary) => {
    setMenu(null);
    setProblem(null);
    try {
      await client.changeArtifact(artifact.id, { pinned: !artifact.pinned });
      changed();
    } catch (error) {
      setProblem((error as Error).message);
    }
  };
  const remove = async (artifact: ArtifactSummary) => {
    setProblem(null);
    try {
      if (!(await askGary(deleteAsk(artifact.title)))) return;
      await client.deleteArtifact(artifact.id);
      setAsking(null);
      changed();
    } catch (error) {
      setProblem((error as Error).message);
    }
  };
  const openMenu = (artifactId: string, x: number, y: number, row: Element) => {
    setAsking(null);
    setMenu({
      id: artifactId,
      row,
      x: Math.max(8, Math.min(x, window.innerWidth - MENU_W - 8)),
      y: Math.max(8, Math.min(y, window.innerHeight - 100)),
    });
  };

  const card = (artifact: ArtifactSummary) => {
    const who = agentOf(agents, artifact.agent);
    return (
      <article
        key={artifact.id}
        className={`art-tile glass${menu?.id === artifact.id ? " menu" : ""}`}
        data-testid="artifact-tile"
        data-pinned={artifact.pinned ? "true" : undefined}
        onContextMenu={(event) => {
          event.preventDefault();
          openMenu(artifact.id, event.clientX, event.clientY, event.currentTarget);
        }}
      >
        <button className="art-open" onClick={() => go({ name: "artifacts", id: artifact.id })} aria-label={`Open ${artifact.title}`}>
          <ArtifactThumb artifact={artifact} />
          <span className="art-tile-text">
            <b title={artifact.title}>
              {artifact.pinned && <Icon name="pin" small />}
              {artifact.title}
            </b>
            <span className="art-tile-meta">
              <i className={`chip idle k-${artifact.kind}`}>
                <Icon name={kindIcon(artifact.kind)} small />
                {kindChip(artifact.kind, artifact.language)}
              </i>
              <span className="art-who">
                <i className="agent-dot" style={{ "--agent": who.colour } as React.CSSProperties} aria-hidden="true" />
                {who.name}
              </span>
              <em className="mono">
                v{artifact.version} · {ago(artifact.updated_at)}
              </em>
            </span>
          </span>
        </button>
        <button
          className="smore art-more"
          aria-label={`More for ${artifact.title}`}
          aria-haspopup="menu"
          aria-expanded={menu?.id === artifact.id}
          title="Pin or delete"
          data-testid="artifact-more"
          onMouseDown={(event) => menu?.id === artifact.id && event.stopPropagation()}
          onClick={(event) => {
            if (menu?.id === artifact.id) return setMenu(null);
            const box = event.currentTarget.getBoundingClientRect();
            openMenu(artifact.id, box.right - MENU_W, box.bottom + 4, event.currentTarget);
          }}
        >
          <Icon name="more" small />
        </button>
        {asking === artifact.id && (
          <div className="art-ask" role="alert" data-testid="artifact-tile-confirm">
            <span>Delete it and every version?</span>
            <button {...part("button", "button-danger")} className="ab sm danger solid" onClick={() => void remove(artifact)} data-testid="artifact-tile-delete-yes">
              Delete
            </button>
            <button {...part("button")} className="ab sm" onClick={() => setAsking(null)}>
              Keep
            </button>
          </div>
        )}
      </article>
    );
  };

  return (
    <>
      <TopBar
        crumbs={
          <>
            <b>Artifacts</b>
            {list.data && <span className="mut mono">{list.data.total}</span>}
          </>
        }
      />
      <div className="art-list" data-testid="artifacts">
        {off && (
          <OffBar
            name="Artifacts"
            what="Gary doesn't make new ones. The ones below stay."
            on={false}
            onChange={(on) =>
              void askGary({
                title: "Turn artifacts on?",
                lines: ["Artifacts", "Gary can make pages, pictures and files of his own again, shown here."],
                yes: "Hold to turn them on",
                hold: true,
              }).then((yes) =>
                yes
                  ? client.changeConfig({ artifacts: { enabled: on } }).then((next) => {
                      put(configKey, next, { persist: true });
                      invalidate(configKey);
                    })
                  : undefined,
              )
            }
            testId="artifacts-on"
          />
        )}
        <div className="art-filters">
          <label className="srch">
            <Icon name="search" small />
            <input
              value={query}
              placeholder="Search titles and content"
              aria-label="Search artifacts"
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => e.key === "Escape" && setQuery("")}
              data-testid="artifacts-search"
            />
          </label>
          <span className="seg sm" role="group" aria-label="Kind">
            {KINDS.map((k) => (
              <button key={k || "all"} className={kind === k ? "on" : ""} onClick={() => setKind(k)} data-testid={`artifacts-kind-${k || "all"}`}>
                {k || "All"}
              </button>
            ))}
          </span>
          <span className="seg sm" role="group" aria-label="Agent">
            <button className={agent === "" ? "on" : ""} onClick={() => setAgent("")}>
              Everyone
            </button>
            {agents.map((a) => (
              <button key={a.id} className={agent === a.id ? "on" : ""} onClick={() => setAgent(a.id)} data-testid={`artifacts-agent-${a.id}`}>
                {a.name}
              </button>
            ))}
          </span>
        </div>
        {problem && (
          <p className="fine err" role="alert">
            {problem}
          </p>
        )}
        {!list.data && !list.error && <Spinner />}
        {list.error && !list.data && <p className="fine err">{list.error.message}</p>}
        {list.data && items.length === 0 && (
          <div {...part("card")} className="art-none glass" data-testid="artifacts-empty">
            <Icon name="artifact" />
            <p>
              {plain
                ? "No artifacts yet. Ask Gary for a page, a chart, a document or a script, and it lands here."
                : "Nothing matches."}
            </p>
          </div>
        )}
        {pinned.length > 0 && (
          <section className="art-group" data-testid="artifacts-pinned">
            <h4>
              <Icon name="pin" small />
              Pinned
            </h4>
            <div className="art-grid">{pinned.map(card)}</div>
          </section>
        )}
        {rest.length > 0 && (
          <section className="art-group">
            {pinned.length > 0 && <h4>Everything else</h4>}
            <div className="art-grid">{rest.map(card)}</div>
          </section>
        )}
      </div>
      {menu &&
        target &&
        createPortal(
          <div
            ref={menuRef}
            className="pop floating smenu"
            role="menu"
            aria-label={target.title}
            style={{ left: menu.x, top: menu.y, width: MENU_W }}
            data-testid="artifact-menu"
          >
            <button role="menuitem" onClick={() => void pin(target)} data-testid="artifact-menu-pin">
              <Icon name="pin" small />
              {target.pinned ? "Unpin" : "Pin"}
            </button>
            <button
              role="menuitem"
              className="danger"
              onClick={() => {
                setMenu(null);
                setAsking(target.id);
              }}
              data-testid="artifact-menu-delete"
            >
              <Icon name="trash" small />
              Delete
            </button>
          </div>,
          document.body,
        )}
    </>
  );
}
