/**
 * Themes: the ones installed on Gary (its own first) and the marketplace (the website's list,
 * through the daemon, which checks every theme again). Each card shows a live preview drawn
 * from that theme's own values. Use applies a theme at once; Preview dresses the whole app in it
 * until Keep or Back (leaving the screen or reloading goes back); Install, Update and Remove
 * change what is installed. See docs/themes.md.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Icon, Spinner } from "../components/Icons";
import { TopBar } from "../components/Shell";
import { ThemePreview } from "../components/ThemePreview";
import { ApiError, type MarketList, type MarketTheme } from "../lib/api";
import { openOutside } from "../lib/artifacts";
import { cacheKey, invalidate } from "../lib/cache";
import { useGary } from "../lib/context";
import { useCached } from "../lib/hooks";
import {
  DEFAULT_ID,
  activeTheme,
  applyTheme,
  checkTheme,
  endPreview,
  type Theme,
  type ThemeEntry,
  type ThemeList,
} from "../lib/theme";
import { hasThemes, themesKey, tookList, useThemeList, useWorn } from "../lib/themes";

/** The website's guide to making a theme. */
export const GUIDE = "https://gary-agent.space/themes/#make";
const REPO = /^[A-Za-z0-9-]{1,39}\/[A-Za-z0-9._-]{1,100}$/;
const SHA = /^[0-9a-f]{40}$/;

/** A link to a theme's folder on GitHub, only from parts that look right. */
export function repoLink(repo: string | undefined, path = "", sha = ""): string | null {
  if (!repo || !REPO.test(repo)) return null;
  const folder = path && /^[A-Za-z0-9._/-]{1,250}$/.test(path) && !path.split("/").some((p) => p === ".." || p === ".") ? path : "";
  const at = SHA.test(sha) ? sha : "HEAD";
  return `https://github.com/${repo}${folder ? `/tree/${at}/${folder}` : ""}`;
}

export const installsText = (n: number | undefined) =>
  !n ? "No installs yet" : n === 1 ? "1 install" : `${n.toLocaleString("en")} installs`;

/** Installed: Gary's own first, then the rest by name; broken ones last. */
export function orderInstalled(themes: ThemeEntry[]): ThemeEntry[] {
  const own = themes.filter((t) => t.id === DEFAULT_ID);
  const rest = themes
    .filter((t) => t.id !== DEFAULT_ID)
    .sort((a, b) => Number(Boolean(a.problem)) - Number(Boolean(b.problem)) || nameOf(a).localeCompare(nameOf(b)));
  return [...own, ...rest];
}

export function nameOf(entry: ThemeEntry): string {
  return entry.theme?.name ?? entry.id;
}

/** Where a market answer that failed still carries the list from before (502 with `stale`). */
export function staleList(error: unknown): (MarketList & { error: string }) | null {
  if (!(error instanceof ApiError) || !error.body) return null;
  const body = error.body as Partial<MarketList>;
  if (!Array.isArray(body.themes)) return null;
  return { themes: body.themes, total: body.total, stale: true, error: error.message };
}

/** The validator's list from a failed install (422), if there is one. */
export function installErrors(error: unknown): string[] {
  const list = error instanceof ApiError ? error.body?.errors : undefined;
  return Array.isArray(list) ? list.filter((e): e is string => typeof e === "string").slice(0, 12) : [];
}

type Problem = { message: string; errors: string[] };

export function Themes() {
  const { client, health } = useGary();
  const on = hasThemes(health.api);
  const list = useThemeList();
  const worn = useWorn();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<"new" | "top">("new");
  const [busy, setBusy] = useState<string | null>(null);
  const [problems, setProblems] = useState<Record<string, Problem>>({});
  const [asking, setAsking] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  // the search waits for a pause in typing
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(q.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [q]);

  const market = useCached<MarketList & { error?: string }>(
    on ? cacheKey(client, `themes:market:${sort}:${query}`) : null,
    () =>
      client.themeMarket(query, sort).catch((error: unknown) => {
        const stale = staleList(error);
        if (stale) return stale;
        throw error;
      }),
    [client, on, sort, query],
    undefined,
    { persist: true },
  );

  // leaving the screen ends a preview: back to what Gary says
  const latest = useRef<ThemeList | null>(null);
  latest.current = list.data;
  const before = useRef<{ id: string; theme: Theme } | null>(null);
  useEffect(
    () => () => {
      if (activeTheme().previewing && before.current) endPreview(latest.current, before.current);
    },
    [],
  );

  const fail = (id: string, error: unknown) =>
    setProblems((all) => ({ ...all, [id]: { message: (error as Error).message, errors: installErrors(error) } }));
  const act = useCallback(
    async (id: string, run: () => Promise<void>) => {
      setBusy(id);
      setDone(null);
      setProblems((all) => {
        const { [id]: _, ...rest } = all;
        return rest;
      });
      try {
        await run();
      } catch (error) {
        fail(id, error);
      } finally {
        setBusy(null);
      }
    },
    [],
  );

  const use = (id: string) =>
    act(id, async () => {
      tookList(client, await client.useTheme(id));
      before.current = null;
    });
  const install = (id: string, sha?: string, then?: "use") =>
    act(id, async () => {
      const { theme } = await client.installTheme(id, sha);
      invalidate(cacheKey(client, "themes:market:"));
      if (then === "use") tookList(client, await client.useTheme(theme.id));
      else {
        invalidate(themesKey(client));
        setDone(id);
      }
      before.current = null;
    });
  const remove = (id: string) =>
    act(id, async () => {
      setAsking(null);
      tookList(client, await client.removeTheme(id));
      invalidate(cacheKey(client, "themes:market:"));
    });
  const preview = (id: string, theme: unknown) => {
    if (!checkTheme(theme)) return;
    if (!worn.previewing) before.current = { id: worn.id, theme: worn.theme };
    applyTheme(id, theme, { preview: true });
  };
  const back = () => {
    if (before.current) endPreview(list.data, before.current);
    before.current = null;
  };

  const installed = useMemo(() => orderInstalled(list.data?.themes ?? []), [list.data]);
  const installedIds = new Set(installed.map((t) => t.id));
  const previewed = worn.previewing;
  const previewedMarket = market.data?.themes.find((t) => t.id === previewed);
  const previewedName = previewed ? (worn.theme.name ?? previewed) : "";
  const keep = () => {
    if (!previewed) return;
    if (installedIds.has(previewed)) void use(previewed);
    else if (previewedMarket) void install(previewed, previewedMarket.sha, "use");
  };

  if (!on) {
    return (
      <>
        <TopBar crumbs={<b>Themes</b>} />
        <section className="glass vpanel">
          <p className="fine">This Gary is too old for themes. Update gary serve to use them.</p>
        </section>
      </>
    );
  }

  return (
    <>
      <TopBar
        crumbs={
          <>
            <b>Themes</b>
            {list.data && <span className="mut mono">{installed.length}</span>}
          </>
        }
      />
      <div className="thm-page" data-testid="themes">
        {previewed && (
          <div className="thm-bar glass" role="status" data-testid="theme-previewing">
            <Icon name="eye" small />
            <span>
              Previewing <b>{previewedName}</b>
            </span>
            <button className="ab sm use" onClick={keep} disabled={busy !== null} data-testid="theme-keep">
              Keep
            </button>
            <button className="ab sm" onClick={back} data-testid="theme-back">
              Back
            </button>
          </div>
        )}

        <section className="thm-group" data-testid="themes-installed">
          <h4>Installed</h4>
          {list.error && !list.data && <p className="fine err">{list.error.message}</p>}
          {!list.data && !list.error && (
            <p className="fine">
              <Spinner /> Loading the themes…
            </p>
          )}
          <div className="thm-grid">
            {installed.map((entry) => {
              const theme = entry.problem ? null : checkTheme(entry.theme);
              const active = list.data?.active === entry.id;
              const link = entry.source === "market" ? repoLink(entry.repo, entry.path, entry.sha) : null;
              return (
                <article
                  key={entry.id}
                  className={`thm-card glass${active ? " on" : ""}${previewed === entry.id ? " pv" : ""}`}
                  data-testid="theme-card"
                  data-id={entry.id}
                >
                  <ThemePreview theme={theme} name={nameOf(entry)} />
                  <div className="thm-body">
                    <div className="thm-name">
                      <b>{nameOf(entry)}</b>
                      {active && (
                        <i className="chip ok" data-testid="theme-active">
                          active
                        </i>
                      )}
                    </div>
                    {theme && (
                      <p className="thm-by">
                        by {theme.author} · v{theme.version} · {theme.scheme}
                      </p>
                    )}
                    {theme?.description && <p className="thm-desc">{theme.description}</p>}
                    <p className="thm-meta mono">
                      {entry.source === "builtin" && "built in"}
                      {entry.source === "file" && `a file in Gary's themes folder`}
                      {entry.source === "market" && entry.sha && `commit ${entry.sha.slice(0, 7)}`}
                      {link && (
                        <a
                          href={link}
                          onClick={(e) => {
                            e.preventDefault();
                            void openOutside(link);
                          }}
                        >
                          {entry.repo}
                          {entry.path ? `/${entry.path}` : ""}
                        </a>
                      )}
                    </p>
                    {entry.problem && (
                      <p className="thm-problem" role="alert" data-testid="theme-problem">
                        Can't be used: {entry.problem}
                      </p>
                    )}
                    <CardProblem problem={problems[entry.id]} />
                    {asking === entry.id ? (
                      <div className="thm-ask" role="alert" data-testid="theme-remove-ask">
                        <span>Remove {nameOf(entry)} from Gary?</span>
                        <button className="ab sm danger solid" onClick={() => void remove(entry.id)} data-testid="theme-remove-yes">
                          Remove
                        </button>
                        <button className="ab sm" onClick={() => setAsking(null)}>
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <div className="thm-acts">
                        {theme && !active && (
                          <button className="ab sm use" disabled={busy !== null} onClick={() => void use(entry.id)} data-testid="theme-use">
                            {busy === entry.id ? <Spinner /> : null} Use
                          </button>
                        )}
                        {theme && !active && previewed !== entry.id && (
                          <button className="ab sm" onClick={() => preview(entry.id, theme)} data-testid="theme-preview-button">
                            Preview
                          </button>
                        )}
                        {entry.source !== "builtin" && (
                          <button className="ab sm danger" disabled={busy !== null} onClick={() => setAsking(entry.id)} data-testid="theme-remove">
                            Remove
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        </section>

        <section className="thm-group" data-testid="themes-market">
          <h4>Marketplace</h4>
          <div className="thm-filters">
            <label className="srch">
              <Icon name="search" small />
              <input
                value={q}
                placeholder="Search the marketplace"
                aria-label="Search the marketplace"
                onChange={(e) => setQ(e.target.value)}
                disabled={market.data?.off}
                data-testid="theme-search"
              />
            </label>
            <span className="seg sm" role="group" aria-label="Order">
              <button className={sort === "new" ? "on" : ""} onClick={() => setSort("new")} data-testid="theme-sort-new">
                New
              </button>
              <button className={sort === "top" ? "on" : ""} onClick={() => setSort("top")} data-testid="theme-sort-top">
                Most installed
              </button>
            </span>
          </div>
          <MarketState market={market} />
          {market.data && !market.data.off && (
            <div className="thm-grid">
              {market.data.themes.map((t) => (
                <MarketCard
                  key={t.id}
                  theme={t}
                  busy={busy}
                  previewed={previewed === t.id}
                  done={done === t.id}
                  problem={problems[t.id]}
                  onInstall={() => void install(t.id, t.sha)}
                  onPreview={() => preview(t.id, t.theme)}
                />
              ))}
            </div>
          )}
        </section>

        <p className="thm-make fine" data-testid="themes-make">
          <Icon name="info" small />
          <span>
            Make your own:{" "}
            <a
              href={GUIDE}
              onClick={(e) => {
                e.preventDefault();
                void openOutside(GUIDE);
              }}
            >
              the guide on gary-agent.space
            </a>
            . A <span className="mono">.json</span> file you put in the <span className="mono">themes</span> folder
            of Gary's home shows up here as its own entry, to try before you publish it.
          </span>
        </p>
      </div>
    </>
  );
}

function CardProblem({ problem }: { problem?: Problem }) {
  if (!problem) return null;
  return (
    <div className="thm-problem" role="alert" data-testid="theme-error">
      <p>{problem.message}</p>
      {problem.errors.length > 0 && (
        <ul className="thm-errs mono" data-testid="theme-errors">
          {problem.errors.map((e) => (
            <li key={e}>{e}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Loading, switched off, the website down (with the list from before, or without), nothing found. */
function MarketState({
  market,
}: {
  market: { data: (MarketList & { error?: string }) | null; error: Error | null };
}) {
  const { data, error } = market;
  if (!data && !error) {
    return (
      <p className="fine" data-testid="market-loading">
        <Spinner /> Asking the marketplace…
      </p>
    );
  }
  if (!data && error) {
    return (
      <div className="thm-note err" role="alert" data-testid="market-error">
        <Icon name="globe" small />
        <span>{error.message}</span>
      </div>
    );
  }
  if (data?.off) {
    return (
      <div className="thm-note" data-testid="market-off">
        <Icon name="globe" small />
        <span>
          The marketplace is switched off on this Gary. Settings &gt; Features turns it on; the installed
          themes keep working.
        </span>
      </div>
    );
  }
  return (
    <>
      {data?.stale && (
        <div className="thm-note quiet" data-testid="market-stale">
          <Icon name="clock" small />
          <span>The marketplace doesn't answer right now. This is the list from before.</span>
        </div>
      )}
      {data && data.themes.length === 0 && (
        <div className="thm-note" data-testid="market-empty">
          <Icon name="search" small />
          <span>No themes match.</span>
        </div>
      )}
    </>
  );
}

function MarketCard({
  theme: t,
  busy,
  previewed,
  done,
  problem,
  onInstall,
  onPreview,
}: {
  theme: MarketTheme;
  busy: string | null;
  previewed: boolean;
  done: boolean;
  problem?: Problem;
  onInstall: () => void;
  onPreview: () => void;
}) {
  const link = typeof t.url === "string" && t.url.startsWith("https://github.com/") ? t.url : repoLink(t.repo, t.path, t.sha);
  return (
    <article className={`thm-card glass${previewed ? " pv" : ""}`} data-testid="market-card" data-id={t.id}>
      <ThemePreview theme={t.theme} name={t.name} />
      <div className="thm-body">
        <div className="thm-name">
          <b>{t.name}</b>
          {t.installed && !t.update && <i className="chip idle">installed</i>}
          {t.update && <i className="chip run">update</i>}
        </div>
        <p className="thm-by">
          by {t.author} · v{t.version} · {t.theme?.scheme}
        </p>
        {t.description && <p className="thm-desc">{t.description}</p>}
        <p className="thm-meta mono">
          {installsText(t.installs)}
          {link && (
            <a
              href={link}
              onClick={(e) => {
                e.preventDefault();
                void openOutside(link);
              }}
            >
              {t.repo}
              {t.path ? `/${t.path}` : ""}
            </a>
          )}
        </p>
        <CardProblem problem={problem} />
        {done && (
          <p className="thm-done" data-testid="theme-installed">
            Installed. Use it from the list above.
          </p>
        )}
        <div className="thm-acts">
          {!t.installed && (
            <button className="ab sm use" disabled={busy !== null} onClick={onInstall} data-testid="theme-install">
              {busy === t.id ? <Spinner /> : null} Install
            </button>
          )}
          {t.update && (
            <button className="ab sm use" disabled={busy !== null} onClick={onInstall} data-testid="theme-update">
              {busy === t.id ? <Spinner /> : null} Update
            </button>
          )}
          {!previewed && (
            <button className="ab sm" onClick={onPreview} data-testid="market-preview">
              Preview
            </button>
          )}
        </div>
      </div>
    </article>
  );
}
