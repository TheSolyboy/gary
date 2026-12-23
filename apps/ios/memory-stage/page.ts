/**
 * The iPhone app's Memory picture: the desktop's own 3D engine (the Stage the Memory screen and
 * Home's MemoryPreview use, with graph.ts, graph3d.ts and clusters.ts behind it), bundled into
 * one HTML file by build.sh and shown in a WKWebView. Nothing here draws memories itself.
 *
 * The page never sees the token: Swift fetches GET /v1/memory/graph and hands the answer in.
 *
 *   Swift -> page  window.gary.setGraph(json), setMatched(ids | null), setSelected(id | null),
 *                  setMotion(bool), home()
 *   page -> Swift  webkit.messageHandlers.gary.postMessage({type: "ready" | "select" | "fail", id?})
 *                  "ready" carries the legend: each type's colour new and old, from graph.ts
 *
 * The theme the phone wears (docs/themes.md) comes as `window.garyTheme`, set by Swift in a user
 * script before this one runs; it is checked again and put on with the desktop's own theme
 * module before the Stage is made, so the picture is drawn in the theme's colours. None (Gary's
 * own theme) leaves the picture exactly as it was. Another theme makes Swift load a new page.
 */

import { Stage } from "../../desktop/src/components/memory3d/stage";
import {
  RECENCY_FLOOR,
  TYPE_ORDER,
  constellation,
  memoryCss,
  type Constellation,
} from "../../desktop/src/lib/graph";
import { expandGraph } from "../../desktop/src/lib/graphShape";
import { applyTheme } from "../../desktop/src/lib/theme";

interface Bridge {
  postMessage(message: unknown): void;
}

function post(message: Record<string, unknown>) {
  const bridge = (window as unknown as { webkit?: { messageHandlers?: { gary?: Bridge } } }).webkit
    ?.messageHandlers?.gary;
  bridge?.postMessage(message);
}

const box = document.getElementById("stage") as HTMLElement;
let scene: Constellation | null = null;
let stage: Stage | null = null;
let failed = false;

function fail() {
  if (failed) return;
  failed = true;
  post({ type: "fail" });
}

/** What the phone lays over the picture: the bank, the search and the legend, and with a memory
 * open its sheet, at half height (MemoryScreen.swift). The picture keeps what it shows between
 * them. In points, which are this page's pixels. */
function cover() {
  const open = (stage?.selectedIndex ?? -1) >= 0;
  stage?.setCover({ top: 118, bottom: open ? Math.round(window.innerHeight * 0.5) : 118 });
}
window.addEventListener("resize", cover);

const wantsMotion = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// the phone's theme, before anything reads a colour (a preview: nothing is kept in the page)
const worn = (window as unknown as { garyTheme?: unknown }).garyTheme;
if (worn) applyTheme("phone", worn, { preview: true, judged: true });

try {
  stage = new Stage(
    box,
    {
      onSelect: (index) => {
        const node = index >= 0 && scene ? scene.graph.nodes[index] : null;
        stage?.setSelected(index);
        cover();
        if (node) stage?.focus(index);
        post({ type: "select", id: node ? node.id : null });
      },
      onHover: () => {},
      onFail: fail,
    },
    wantsMotion,
  );
  cover();
} catch {
  fail();
}

const api = {
  /** The answer of GET /v1/memory/graph, as it came (the compact shape since API 13). */
  setGraph(graph: unknown) {
    if (!stage) return;
    scene = constellation(expandGraph(graph));
    stage.setData(scene);
    cover();
  },
  /** Ids that match a search (lit up, the rest dimmed), or null for no search. */
  setMatched(ids: string[] | null) {
    if (!stage || !scene) return;
    if (!ids) {
      stage.setMatched(null);
      return;
    }
    const out = new Set<number>();
    for (const id of ids) {
      const index = scene.index.get(id);
      if (index !== undefined) out.add(index);
    }
    stage.setMatched(out);
  },
  setSelected(id: string | null) {
    if (!stage || !scene) return;
    const index = id ? (scene.index.get(id) ?? -1) : -1;
    stage.setSelected(index);
    cover();
    if (index >= 0) stage.focus(index);
  },
  setMotion(motion: boolean) {
    stage?.setMotion(motion);
  },
  home() {
    stage?.setSelected(-1);
    cover();
    stage?.home(true);
  },
  /** For a check from Swift or a test: how many memories are drawn and how fast. */
  info() {
    return {
      nodes: scene?.graph.nodes.length ?? 0,
      fps: stage?.framesPerSecond ?? 0,
      running: stage?.isRunning ?? false,
      failed,
    };
  },
};

(window as unknown as { gary: typeof api }).gary = api;
// the legend's colours come from the engine too, so the phone never keeps its own copy
const legend = TYPE_ORDER.map((type) => ({
  type,
  fresh: memoryCss(type, 1),
  old: memoryCss(type, RECENCY_FLOOR),
}));
post(failed ? { type: "fail" } : { type: "ready", legend });
