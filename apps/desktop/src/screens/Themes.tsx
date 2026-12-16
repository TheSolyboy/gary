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
import { GuardButton, Protected, askGary } from "../components/Guard";
import { ApiError, type MarketList, type MarketTheme } from "../lib/api";
import { openOutside } from "../lib/artifacts";
import { cacheKey, invalidate, put } from "../lib/cache";
import { useGary } from "../lib/context";
import { useCached } from "../lib/hooks";
import {
  DEFAULT_ID,
  activeTheme,
  applyTheme,
  checkTheme,
  entryProblem,
  isOwn,
  usable,
  endPreview,
  hasFiles,
  type Theme,
  type ThemeEntry,
  type ThemeList,
} from "../lib/theme";
import { OWN_LOOK, themeLabel, themeName } from "../lib/themeLabel";
import { REFUSED_THEME_NAME, themeNameProblem } from "../lib/themeNames";
import { hasThemes, themesKey, tookList, useThemeList, useWorn } from "../lib/themes";
import { goPlain, useLook } from "../lib/look";
import { part } from "../lib/parts";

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

/** How an installed entry is named on the screen: Gary's own look by the app's own words, any
 * other as a theme (its name in quotes, and its id beside it). */
export function shownName(entry: ThemeEntry): string {
  return entry.id === DEFAULT_ID ? OWN_LOOK : themeName(usable(entry)?.name);
}

/** Why a marketplace theme is not offered: its name or author, as listed or in its own JSON,
 * passes for Gary or his own look. It then shows under the app's words and cannot be previewed
 * or installed from here (GaryKit `MarketTheme.refusal` on the phone). */
export function marketRefusal(t: MarketTheme): string | null {
  const own = (t.theme ?? {}) as { name?: unknown; author?: unknown };
  return themeNameProblem(t.name, t.author) ?? themeNameProblem(own.name, own.author);
}

/** Where a market answer that failed still carries the list from before (502 with `stale`). */
export function staleList(error: unknown): (MarketList & { error: string }) | null {
  if (!(error instanceof ApiError) || !error.body) return null;
  const body = error.body as Partial<MarketList>;
  if (!Array.isArray(body.themes)) return null;
  return { themes: body.themes, total: body.total, stale: true, error: error.message };
}

/** What a theme may and may not touch, in one line (docs/themes.md). */
export const REACH =
  "A theme can restyle the whole app, layout too, except the approval and secret cards, the preview bar, Settings, the Vault and the sign-in: they keep Gary's own layout in the theme's colours. Ctrl Shift 0 always brings Gary's own look back.";

/** Whether a theme restyles the layout (it has a stylesheet). */
export function restyles(theme: Theme | null | undefined): boolean {
  return Boolean(theme?.css);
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
  const look = useLook();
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
  const before = useRef<{ id: string; rev?: string; theme: Theme } | null>(null);
  // a marketplace theme installed only to be previewed (its files come from Gary): Back removes it
  const onlyForPreview = useRef<string | null>(null);
  useEffect(
    () => () => {
      if (activeTheme().previewing && before.current) endPreview(latest.current, before.current);
      const temporary = onlyForPreview.current;
      onlyForPreview.current = null;
      if (temporary) void client.removeTheme(temporary).then((next) => tookList(client, next), () => undefined);
    },
    [client],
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

  /** Make a theme Gary's: no preview first. */
  const useNow = (id: string) =>
    act(id, async () => {
      tookList(client, await client.useTheme(id));
      before.current = null;
      onlyForPreview.current = null;
    });
  /** Use: at once, or as a preview first when the theme has a stylesheet (Keep makes it Gary's). */
  const use = (entry: ThemeEntry, theme: Theme) => {
    if (restyles(theme)) preview(entry.id, theme, entry.rev);
    else void useNow(entry.id);
  };
  /**
   * Install. With a stylesheet or a picture it goes on as a preview (its files are Gary's now):
   * "preview" keeps it installed whatever Keep or Back, "try" (Preview on a theme not installed)
   * removes it again on Back.
   */
  const install = (id: string, sha?: string, then?: "use" | "preview" | "try") =>
    act(id, async () => {
      const { theme } = await client.installTheme(id, sha);
      invalidate(cacheKey(client, "themes:market:"));
      if (then === "use") {
        tookList(client, await client.useTheme(theme.id));
        before.current = null;
        onlyForPreview.current = null;
        return;
      }
      const next = await client.themes();
      put(themesKey(client), next, { persist: true });
      invalidate(themesKey(client));
      const entry = next.themes.find((t) => t.id === theme.id);
      const checked = usable(entry);
      if (entry && checked && then) {
        if (then === "try") onlyForPreview.current = entry.id;
        preview(entry.id, checked, entry.rev);
      } else setDone(id);
    });
  const remove = (id: string) =>
    act(id, async () => {
      setAsking(null);
      const entry = list.data?.themes.find((t) => t.id === id);
      const yes = await askGary({
        title: "Remove this theme from Gary?",
        lines: [
          entry ? (id === DEFAULT_ID ? OWN_LOOK : themeLabel(usable(entry)?.name, id)) : id,
          entry?.source === "file" ? "Its file and the files in its folder are deleted for good." : "It can be installed again from the marketplace.",
        ],
        yes: "Remove",
        danger: true,
      });
      if (!yes) return;
      tookList(client, await client.removeTheme(id));
      invalidate(cacheKey(client, "themes:market:"));
    });
  const preview = (id: string, theme: unknown, rev?: string) => {
    if (!checkTheme(theme)) return;
    const now = activeTheme();
    if (!now.previewing) before.current = { id: now.id, rev: now.rev, theme: now.theme };
    applyTheme(id, theme, { preview: true, rev });
  };
  const back = () => {
    if (before.current) endPreview(list.data, before.current);
    before.current = null;
    const temporary = onlyForPreview.current;
    onlyForPreview.current = null;
    if (temporary) void act(temporary, async () => tookList(client, await client.removeTheme(temporary)));
  };

  const installed = useMemo(() => orderInstalled(list.data?.themes ?? []), [list.data]);
  const installedIds = new Set(installed.map((t) => t.id));
  const previewed = worn.previewing;
  const previewedMarket = market.data?.themes.find((t) => t.id === previewed);
  const previewedName = previewed ? themeName(worn.theme.name) : "";
  const keep = () => {
    if (!previewed) return;
    if (installedIds.has(previewed)) void useNow(previewed);
    else if (previewedMarket) void install(previewed, previewedMarket.sha, "use");
  };

  if (!on) {
    return (
      <>
        <TopBar crumbs={<b>Themes</b>} />
        <section {...part("card")} className="glass vpanel">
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
          // in the protected zone: no theme's stylesheet can hide, cover or dress up Keep and Back
          <Protected place="top">
            <div className="thm-bar glass" role="status" data-testid="theme-previewing" data-ink-card>
              <Icon name="eye" small />
              <span>
                Previewing the theme <b data-testid="previewing-name">{previewedName}</b>{" "}
                <span className="mono" data-testid="previewing-id">({previewed})</span>
                {look.loading && " (its files are on their way)"}
              </span>
              <GuardButton className="ab sm use" onClick={keep} disabled={busy !== null} testId="theme-keep">
                Keep
              </GuardButton>
              <button className="ab sm" onClick={back} disabled={busy !== null} data-testid="theme-back">
                Back
              </button>
            </div>
          </Protected>
        )}
        {!previewed && look.sheetOn && worn.id !== DEFAULT_ID && (
          // which look this window wears, said by Gary in the protected zone: this screen wears the
          // theme's stylesheet, which can hide or dress up any card in the list below
          <Protected place="top">
            <div className="thm-bar glass" role="status" data-testid="theme-worn" data-ink-card>
              <Icon name="shield" small />
              <span>
                This window wears the theme <b data-testid="theme-worn-name">{themeName(worn.theme.name)}</b>{" "}
                <span className="mono" data-testid="theme-worn-id">({worn.id})</span>, by {themeName(worn.theme.author)}, not{" "}
                {OWN_LOOK}. Ctrl Shift 0 always brings {OWN_LOOK} back.
              </span>
              <GuardButton className="ab sm" onClick={goPlain} testId="theme-worn-own">
                {OWN_LOOK}
              </GuardButton>
            </div>
          </Protected>
        )}
        <p className="thm-reach fine" data-testid="themes-reach">
          <Icon name="shield" small />
          <span>{REACH}</span>
        </p>
        {look.error && (
          <p className="thm-problem" role="alert" data-testid="theme-look-error">
            The theme's files could not be worn: {look.error}
          </p>
        )}
        {look.unsupported && (
          <p className="thm-note quiet fine" data-testid="theme-no-css">
            This window cannot wear a theme's stylesheet safely, so it shows the theme's colours, picture and
            choices only.
          </p>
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
              const theme = usable(entry);
              const problem = entryProblem(entry);
              const active = list.data?.active === entry.id;
              const link = entry.source === "market" ? repoLink(entry.repo, entry.path, entry.sha) : null;
              return (
                <article
                  key={entry.id}
                  className={`thm-card glass${active ? " on" : ""}${previewed === entry.id ? " pv" : ""}`}
                  data-testid="theme-card"
                  data-id={entry.id}
                >
                  <ThemePreview theme={theme} name={shownName(entry)} own={isOwn(entry)} />
                  <div className="thm-body">
                    <div className="thm-name">
                      <b data-testid="theme-name">{shownName(entry)}</b>
                      {active && (
                        <i className="chip ok" data-testid="theme-active">
                          active
                        </i>
                      )}
                      {restyles(theme) && (
                        <i className="chip run" data-testid="theme-restyles" title="It has a stylesheet: it changes the layout too">
                          layout
                        </i>
                      )}
                    </div>
                    {theme && (
                      <p className="thm-by">
                        by {entry.id === DEFAULT_ID ? theme.author : themeName(theme.author)} · v{theme.version} · {theme.scheme}
                      </p>
                    )}
                    {theme?.description && <p className="thm-desc">{theme.description}</p>}
                    <p className="thm-meta mono">
                      {entry.source === "builtin" && "built in"}
                      {entry.source === "file" && (
                        <>
                          <span className="thm-id" data-testid="theme-id">
                            {entry.id}
                          </span>
                          {`a file in Gary's themes folder`}
                        </>
                      )}
                      {entry.source === "market" && entry.sha && `commit ${entry.sha.slice(0, 7)}`}
                      {entry.source === "market" &&
                        (link ? (
                          <a
                            href={link}
                            data-testid="theme-id"
                            onClick={(e) => {
                              e.preventDefault();
                              void openOutside(link);
                            }}
                          >
                            {entry.id}
                          </a>
                        ) : (
                          <span className="thm-id" data-testid="theme-id">
                            {entry.id}
                          </span>
                        ))}
                    </p>
                    {problem && (
                      <p className="thm-problem" role="alert" data-testid="theme-problem">
                        Can't be used: {problem}
                      </p>
                    )}
                    <CardProblem problem={problems[entry.id]} />
                    {asking === entry.id ? (
                      <div className="thm-ask" role="alert" data-testid="theme-remove-ask">
                        <span>Remove {shownName(entry)} from Gary?</span>
                        <button {...part("button", "button-danger")} className="ab sm danger solid" onClick={() => void remove(entry.id)} data-testid="theme-remove-yes">
                          Remove
                        </button>
                        <button {...part("button")} className="ab sm" onClick={() => setAsking(null)}>
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <div className="thm-acts">
                        {theme && !active && (
                          <button {...part("button", "button-primary")} className="ab sm use" disabled={busy !== null} onClick={() => use(entry, theme)} data-testid="theme-use">
                            {busy === entry.id ? <Spinner /> : null} Use
                          </button>
                        )}
                        {theme && !active && previewed !== entry.id && (
                          <button {...part("button")} className="ab sm" onClick={() => preview(entry.id, theme, entry.rev)} data-testid="theme-preview-button">
                            Preview
                          </button>
                        )}
                        {entry.source !== "builtin" && (
                          <button {...part("button", "button-danger")} className="ab sm danger" disabled={busy !== null} onClick={() => setAsking(entry.id)} data-testid="theme-remove">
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
                  onInstall={() => void install(t.id, t.sha, t.has_css || hasFiles(checkTheme(t.theme)) ? "preview" : undefined)}
                  onPreview={() =>
                    t.has_css || hasFiles(checkTheme(t.theme)) ? void install(t.id, t.sha, t.installed ? "preview" : "try") : preview(t.id, t.theme)
                  }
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
            . A <span className="mono">.json</span> file, or a folder with <span className="mono">gary-theme.json</span>{" "}
            and its stylesheet and pictures, put in the <span className="mono">themes</span> folder of Gary's home
            shows up here as its own entry, to try before you publish it.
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
  const refusal = marketRefusal(t);
  const name = refusal ? REFUSED_THEME_NAME : themeName(t.name);
  return (
    <article className={`thm-card glass${previewed ? " pv" : ""}`} data-testid="market-card" data-id={t.id}>
      <ThemePreview theme={refusal ? null : t.theme} name={name} />
      <div className="thm-body">
        <div className="thm-name">
          <b data-testid="theme-name">{name}</b>
          {t.installed && !t.update && <i className="chip idle">installed</i>}
          {t.update && <i className="chip run">update</i>}
          {t.has_css && (
            <i className="chip run" data-testid="market-restyles" title="It has a stylesheet: it changes the layout too">
              layout
            </i>
          )}
        </div>
        <p className="thm-by">
          {refusal ? "" : `by ${themeName(t.author)} · `}v{t.version} · {t.theme?.scheme}
        </p>
        {t.description && !refusal && <p className="thm-desc">{t.description}</p>}
        <p className="thm-meta mono">
          {installsText(t.installs)}
          {link ? (
            <a
              href={link}
              data-testid="theme-id"
              onClick={(e) => {
                e.preventDefault();
                void openOutside(link);
              }}
            >
              {t.id}
            </a>
          ) : (
            <span className="thm-id" data-testid="theme-id">
              {t.id}
            </span>
          )}
        </p>
        {refusal && (
          <p className="thm-problem" role="alert" data-testid="theme-problem">
            Can't be installed: {refusal}
          </p>
        )}
        <CardProblem problem={problem} />
        {done && (
          <p className="thm-done" data-testid="theme-installed">
            Installed. Use it from the list above.
          </p>
        )}
        <div className="thm-acts">
          {!t.installed && !refusal && (
            <button {...part("button", "button-primary")} className="ab sm use" disabled={busy !== null} onClick={onInstall} data-testid="theme-install">
              {busy === t.id ? <Spinner /> : null} Install
            </button>
          )}
          {t.update && !refusal && (
            <button {...part("button", "button-primary")} className="ab sm use" disabled={busy !== null} onClick={onInstall} data-testid="theme-update">
              {busy === t.id ? <Spinner /> : null} Update
            </button>
          )}
          {!previewed && !refusal && (
            <button {...part("button")} className="ab sm" onClick={onPreview} data-testid="market-preview">
              Preview
            </button>
          )}
        </div>
      </div>
    </article>
  );
}
