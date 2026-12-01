/**
 * The compact shape of GET /v1/memory/graph (API 13: one array per memory, only what the
 * pictures draw) and the Memory objects the pictures use. No side effects, so the iPhone's
 * bundled Stage (apps/ios/memory-stage/page.ts) uses it too.
 */

import { type GraphEdge, type Memory, type MemoryGraph, LINK_TYPES } from "./api";

const FIELDS = ["id", "fact_type", "saved", "text", ...LINK_TYPES] as const;
/** How much of a memory's text the compact shape carries (gary/memory/graphcache.py). */
const COMPACT_TEXT = 140;

/**
 * The compact answer (API 13: one array per memory) as the Memory objects the pictures use.
 * Only id, type, date, the first words and the link counts are there (`short`); the detail
 * panel asks for the rest of one memory when it opens. A full answer comes back as it is.
 */
export function expandGraph(raw: unknown): MemoryGraph {
  const data = raw as {
    bank: string;
    total: number;
    shape?: string;
    fields?: string[];
    nodes: unknown[];
    edges: GraphEdge[];
  };
  if (data.shape !== "compact") return data as unknown as MemoryGraph;
  const at = (name: string) => data.fields?.indexOf(name) ?? -1;
  const [id, type, saved, text] = ["id", "fact_type", "saved", "text"].map(at);
  const links = LINK_TYPES.map(at);
  const nodes: Memory[] = (data.nodes as unknown[][]).map((row) => {
    const when =
      typeof row[saved] === "number" ? new Date((row[saved] as number) * 1000).toISOString() : null;
    return {
      id: String(row[id]),
      text: String(row[text] ?? ""),
      fact_type: (row[type] as string | null) ?? null,
      date: when,
      mentioned_at: when,
      occurred_start: null,
      entities: [],
      tags: [],
      proof_count: null,
      context: null,
      document_id: null,
      short: true,
      links: Object.fromEntries(
        LINK_TYPES.map((name, k) => [name, Number(row[links[k]] ?? 0)]),
      ) as Memory["links"],
    };
  });
  return { bank: data.bank, total: data.total, nodes, edges: data.edges };
}

/** `graph` back in the compact shape, as text (to keep it after a change made here). */
export function compactGraph(graph: MemoryGraph): string {
  const nodes = graph.nodes.map((node) => {
    const when = node.mentioned_at || node.date;
    const saved = when ? Math.floor(Date.parse(when) / 1000) : null;
    const text =
      node.text.length <= COMPACT_TEXT
        ? node.text
        : `${node.text.slice(0, COMPACT_TEXT - 1).trimEnd()}…`;
    return [
      node.id,
      node.fact_type,
      saved !== null && Number.isFinite(saved) ? saved : null,
      text,
      ...LINK_TYPES.map((name) => node.links?.[name] ?? 0),
    ];
  });
  return JSON.stringify({
    bank: graph.bank,
    total: graph.total,
    shape: "compact",
    fields: FIELDS,
    nodes,
    edges: graph.edges,
  });
}
