/**
 * Home's Memory section: one band under the rest of Home. A small live picture of the cloud
 * with the three big numbers, what the memory holds (kinds and links as cell bars), how much
 * was saved over time (stacked dot columns, 1d to 90d) and the documents memories were last
 * made from. It only reads; the picture loads after Home has drawn.
 */

import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import {
  MEMORY_HOME_API,
  MEMORY_PERIODS,
  type MemoryBucket,
  type MemoryGraph,
  type MemoryPeriod,
  type MemoryStats,
} from "../lib/api";
import { openSettings, useGary, type Route } from "../lib/context";
import { useAgents } from "../lib/agents";
import { useBanks } from "../lib/memoryBank";
import { flowScene } from "../lib/memoryFlow";
import { PREVIEW_MAX, hotGraph, loadGraph, type GraphAsk } from "../lib/graphStore";
import { useCached, useThemeStamp } from "../lib/hooks";
import { cacheKey } from "../lib/cache";
import {
  KIND_ORDER,
  LINK_ORDER,
  bucketLabel,
  bucketTotal,
  cellRow,
  documentRoute,
  documentTitle,
  isoSeconds,
  mergeBuckets,
  parts,
  periodLabel,
  stackCells,
} from "../lib/homeMemory";
import { ago, compactNumber } from "../lib/strings";
import { Constellation } from "./Constellation";
import { Icon, Spinner } from "./Icons";
import { BankPicker } from "./Pickers";
import { useMotion, webglWorks } from "./MemoryView";
import { part } from "../lib/parts";

const MemoryPreview = lazy(() => import("./memory3d/MemoryPreview"));

/** The most memories Home's cloud draws (an even sample of the whole bank; the chat's Memory
 * card draws the same). */
export { PREVIEW_MAX };
const CHART_ROWS = 9;
const CHART_COLUMNS = 30;
const BAR_CELLS = 36;
const NO_HIDDEN = new Set<number>();
/** How many of the latest memory documents the band lists. */
export const DOCUMENTS = 4;

export function HomeMemory({
  stats,
  error,
  go,
}: {
  stats: MemoryStats | null;
  error: Error | null;
  go: (r: Route) => void;
}) {
  const { client, status, health } = useGary();
  const on = status?.memory ?? null;
  const fresh = (health.api ?? 1) >= MEMORY_HOME_API;
  const [period, setPeriod] = useState<MemoryPeriod>("7d");
  const ready = on === true && !error;
  const agents = useAgents(client, health.api ?? 1);
  const { banks, bank, chosen, choose } = useBanks(client, health.api ?? 1, on === true);
  // Gary's own bank comes from Home (the status card counts it too); another agent's is read here
  // each opens with what it showed last time (lib/cache.ts) and refreshes behind it
  const keep = { persist: true };
  const theirs = useCached(
    ready && bank ? cacheKey(client, `memory:stats:${bank}`) : null,
    () => (ready && bank ? client.memoryStats(bank) : Promise.resolve(null)),
    [client, ready, bank],
    60_000,
    keep,
  );
  const shown = bank ? theirs.data : stats;
  const series = useCached(
    ready && fresh ? cacheKey(client, `memory:series:${bank ?? ""}:${period}`) : null,
    () => (ready && fresh ? client.memoryTimeseries(period, "created_at", bank) : Promise.resolve(null)),
    [client, ready, fresh, period, bank],
    60_000,
    keep,
  );
  const documents = useCached(
    ready && fresh ? cacheKey(client, `memory:documents:${bank ?? ""}`) : null,
    () => (ready && fresh ? client.memoryDocuments(DOCUMENTS, bank) : Promise.resolve(null)),
    [client, ready, fresh, bank],
    60_000,
    keep,
  );

  const open = () => go({ name: "memory" });

  if (on === null) return null; // not connected yet: nothing to say
  if (!on || error) {
    return (
      <section className="hmem" data-testid="home-memory" aria-label="Memory" {...part("home-memory")}>
        <div {...part("card")} className="hm-note glass" data-testid="home-memory-note">
          <div className="qi">
            <Icon name="memory" />
          </div>
          <span>
            {!on
              ? "Memory is off, so Gary forgets between sessions. Turn it on with enabled = true under [memory] in config.toml."
              : error?.message || "The memory does not answer right now."}
          </span>
        </div>
      </section>
    );
  }

  const pending = shown?.pending_consolidation ?? 0;
  return (
    <section className="hmem" data-testid="home-memory" aria-label="Memory" {...part("home-memory")}>
      <div className="sh" {...part("section-heading")}>
        <h2>Memory</h2>
        {banks.length > 0 ? (
          <BankPicker
            banks={banks}
            chosen={chosen}
            agents={agents}
            onPick={choose}
            onManage={() => openSettings(go, "agents")}
          />
        ) : (
          shown && <span className="hm-bank mono">bank {shown.bank}</span>
        )}
        {pending > 0 && (
          <i className="chip run" data-testid="home-memory-pending">
            <Spinner />
            consolidating {compactNumber(pending)}
          </i>
        )}
        <button className="va" onClick={open}>
          Open memory <Icon name="arrow" small />
        </button>
      </div>
      <div className={`mband ${fresh ? "" : "old"}`}>
        <CloudCard key={bank ?? ""} stats={shown} bank={bank} onOpen={open} />
        <HoldsCard stats={shown} />
        {fresh && (
          <TimeCard
            period={period}
            onPeriod={setPeriod}
            data={series.data}
            failed={series.error}
          />
        )}
        {fresh && (
          <div {...part("card")} className="card glass hm-docs" data-testid="home-memory-docs">
            <div className="ch">
              <b>Recently saved</b>
              <em>{documents.data ? `${compactNumber(documents.data.total)} documents` : ""}</em>
            </div>
            {documents.data?.items.length === 0 && <div className="none">Nothing saved yet.</div>}
            {documents.error && !documents.data && (
              <div className="none">{documents.error.message}</div>
            )}
            {documents.data?.items.map((doc) => {
              const title = documentTitle(doc);
              const when = isoSeconds(doc.updated_at);
              return (
                <button
                  className="hm-doc"
                  key={doc.id}
                  onClick={() => go(documentRoute(doc))}
                  title={doc.gary_session ? "Open the session" : "Show its memories"}
                >
                  <Icon name={doc.gary_session ? "chat" : "file"} small />
                  <span className="nm">
                    <b className={title.plain ? "" : "mono id"}>{title.text}</b>
                    <em>
                      {doc.memories} {doc.memories === 1 ? "memory" : "memories"}
                      {!doc.gary_session && doc.context ? ` · ${doc.context}` : ""}
                    </em>
                  </span>
                  <span className="mut mono">{when ? ago(when) : ""}</span>
                </button>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}

/** The cloud, turning slowly, with the three big numbers over its foot. */
function CloudCard({
  stats,
  bank,
  onOpen,
}: {
  stats: MemoryStats | null;
  bank: string | null;
  onOpen: () => void;
}) {
  const { client, health } = useGary();
  const motion = useMotion();
  // the 3D picture is built in the theme's colours: a new theme builds it again
  const stamp = useThemeStamp();
  const api = health.api ?? 1;
  // every memory of the bank, the same picture the Memory page opens with (lib/graphStore.ts:
  // kept in memory and IndexedDB with Gary's ETag), so each warms the other
  const ask: GraphAsk = useMemo(() => ({ bank, limit: "all" }), [bank]);
  const [graph, setGraph] = useState<MemoryGraph | null>(() => hotGraph(client, ask)?.graph ?? null);
  const [failed, setFailed] = useState(false);
  // the picture starts (a WebGL context, its shaders) only once Home has drawn and the page is
  // idle, even from the cache: leaving Home at once then costs nothing
  const [drawn, setDrawn] = useState(false);
  const webgl = useMemo(() => webglWorks(), []);

  // after Home has drawn: the picture is the last thing on it to load
  useEffect(() => {
    const abort = new AbortController();
    const start = () => {
      setDrawn(true);
      loadGraph(client, api, ask, (tagged) => setGraph(tagged.graph), abort.signal).catch(() => {});
    };
    const idle = window.requestIdleCallback
      ? window.requestIdleCallback(() => void start(), { timeout: 1200 })
      : window.setTimeout(() => void start(), 300);
    return () => {
      abort.abort();
      if (window.cancelIdleCallback) window.cancelIdleCallback(idle);
      else window.clearTimeout(idle);
    };
  }, [client, ask, api]);

  // the whole bank, drawn by the 3D engine as a scaled-down Memory page (the chat's Memory card
  // draws the same scene); the flat map without WebGL draws an even sample
  const flat = !webgl || failed;
  const scene = useMemo(
    () =>
      drawn && graph && graph.nodes.length ? flowScene(graph, [], flat ? PREVIEW_MAX : Infinity) : null,
    [graph, drawn, flat],
  );
  let picture: ReactNode = null;
  if (scene && webgl && !failed) {
    picture = (
      <Suspense fallback={null}>
        <MemoryPreview key={stamp} scene={scene} motion={motion} onFail={() => setFailed(true)} />
      </Suspense>
    );
  } else if (scene) {
    picture = (
      <div className="hm-flat" data-testid="memory-preview-flat" aria-hidden="true">
        <Constellation scene={scene} selected={-1} matched={null} hidden={NO_HIDDEN} onSelect={() => {}} />
      </div>
    );
  } else if (graph && drawn) {
    picture = <div className="hm-empty">Nothing remembered yet.</div>;
  }

  return (
    <button
      {...part("card")} className="card glass hm-cloud"
      onClick={onOpen}
      aria-label="Open memory"
      data-testid="home-memory-cloud"
    >
      <div className="hm-pic">{picture}</div>
      <div className="hm-nums">
        <Num label="memories" value={stats?.total} />
        <Num label="documents" value={stats?.documents} />
        <Num label="links" value={stats?.links} />
      </div>
    </button>
  );
}

function Num({ label, value }: { label: string; value: number | undefined }) {
  return (
    <div className="hm-num">
      <b className="mono">{value === undefined ? "–" : compactNumber(value)}</b>
      <span>{label}</span>
    </div>
  );
}

/** What the memory holds: its kinds, and its links by type, as bars of cells. */
function HoldsCard({ stats }: { stats: MemoryStats | null }) {
  const kinds = parts(stats?.kinds, KIND_ORDER);
  const links = stats?.links_by_type ? parts(stats.links_by_type, LINK_ORDER) : null;
  return (
    <div {...part("card")} className="card glass hm-mix" data-testid="home-memory-mix">
      <CellBar title="Kinds" total={kinds.total} split={kinds.parts} />
      {links && <CellBar title="Links" total={links.total} split={links.parts} />}
    </div>
  );
}

function CellBar({
  title,
  total,
  split,
}: {
  title: string;
  total: number;
  split: ReturnType<typeof parts>["parts"];
}) {
  const cells = cellRow(
    split.map((p) => p.key),
    split.map((p) => p.count),
    total > 0 ? BAR_CELLS : 0,
    BAR_CELLS,
  );
  return (
    <div className="hm-split">
      <div className="hm-sh">
        <span>{title}</span>
        <em className="mono">{compactNumber(total)}</em>
      </div>
      <div
        className="hm-cells"
        role="img"
        aria-label={`${title}: ${split.map((p) => `${p.key} ${p.count}`).join(", ")}`}
      >
        {cells.map((key, i) => (
          <i key={i} className={key ? `k-${key}` : ""} />
        ))}
      </div>
      <div className={`hm-legend n${split.length}`}>
        {split.map((p) => (
          <div key={p.key}>
            <span className="hm-key">
              <i className={`sw k-${p.key}`} />
              {p.key}
            </span>
            <b className="mono">{compactNumber(p.count)}</b>
            <em className="mono">{p.percent}%</em>
          </div>
        ))}
      </div>
    </div>
  );
}

/** Memories saved per hour or day, stacked by kind, with the range to look over. */
function TimeCard({
  period,
  onPeriod,
  data,
  failed,
}: {
  period: MemoryPeriod;
  onPeriod: (p: MemoryPeriod) => void;
  data: { trunc: string; period: string; buckets: MemoryBucket[] } | null;
  failed: Error | null;
}) {
  const buckets = useMemo(
    () => (data && data.period === period ? mergeBuckets(data.buckets, CHART_COLUMNS) : null),
    [data, period],
  );
  const max = buckets ? Math.max(0, ...buckets.map(bucketTotal)) : 0;
  const total = buckets ? buckets.reduce((a, b) => a + bucketTotal(b), 0) : null;
  const trunc = data?.trunc ?? "day";
  const merged = data && buckets ? buckets.length < data.buckets.length : false;
  return (
    <div {...part("card")} className="card glass hm-time" data-testid="home-memory-time">
      <div className="ch">
        <b>Saved over time</b>
        <div className="seg sm" role="tablist" aria-label="Range">
          {MEMORY_PERIODS.map((p) => (
            <button
              key={p}
              role="tab"
              aria-selected={period === p}
              className={period === p ? "on" : ""}
              onClick={() => onPeriod(p)}
            >
              {p}
            </button>
          ))}
        </div>
      </div>
      <div className="hm-total">
        <b className="mono">{total === null ? "–" : compactNumber(total)}</b>
        <span>{periodLabel(period)}</span>
      </div>
      {buckets ? (
        <div
          className={`hm-chart ${buckets.length <= 12 ? "few" : ""}`}
          role="img"
          aria-label={`Memories saved per ${merged ? "few days" : trunc}, ${periodLabel(period)}`}
        >
          {buckets.map((bucket) => (
            <div
              className="hm-col"
              key={bucket.time}
              title={`${bucketLabel(bucket.time, trunc)}: ${bucket.world} world, ${bucket.experience} experience, ${bucket.observation} observation`}
            >
              {stackCells(bucket, max, CHART_ROWS).map((kind, row) => (
                <i key={row} className={kind ? `k-${kind}` : ""} />
              ))}
            </div>
          ))}
        </div>
      ) : (
        <div className="hm-chart wait">{failed ? <span>{failed.message}</span> : null}</div>
      )}
      <div className="cx">
        <span>{buckets?.length ? bucketLabel(buckets[0].time, trunc) : ""}</span>
        <span className="hm-keys">
          {KIND_ORDER.map((kind) => (
            <span key={kind}>
              <i className={`sw k-${kind}`} />
              {kind}
            </span>
          ))}
        </span>
        <span>{buckets?.length ? bucketLabel(buckets[buckets.length - 1].time, trunc) : ""}</span>
      </div>
    </div>
  );
}
