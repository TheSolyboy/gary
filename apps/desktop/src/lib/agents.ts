/**
 * The agents of the Gary this app talks to: read from /v1/agents (API 6), with Gary alone for an
 * older daemon. `useAgents` polls while a screen shows their state; the list is shared, so every
 * screen draws the same names and colours. The last list is kept (lib/cache.ts), so a cold start
 * shows the agents at once.
 */

import { useEffect, useSyncExternalStore } from "react";
import { ATTACH_API, type Agent, type GaryClient } from "./api";
import { cacheKey, onCacheClear, peek, put, watch } from "./cache";
import { GARY_COLOUR } from "./quiff";

export const GARY: Agent = {
  id: "gary",
  name: "Gary",
  colour: GARY_COLOUR,
  model: "",
  effort: null,
  bank: "",
  prompt: null,
  state: "idle",
  running: 0,
};

let agents: Agent[] = [];
const listeners = new Set<() => void>();
// another daemon, or signed out: the next one's agents are not these
onCacheClear(() => publish([]));

function publish(next: Agent[]) {
  agents = next;
  for (const listener of listeners) listener();
}

export async function loadAgents(client: GaryClient, api: number): Promise<Agent[]> {
  if (api < ATTACH_API) {
    publish([]);
    return [];
  }
  try {
    const { agents: list } = await client.agents();
    put(cacheKey(client, "agents"), list, { persist: true });
    publish(list);
    return list;
  } catch {
    return agents;
  }
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** The agents, kept fresh every `everyMs` while the caller is on screen (0: once). */
export function useAgents(client: GaryClient, api: number, everyMs = 0): Agent[] {
  if (!agents.length && api >= ATTACH_API) {
    const kept = peek<Agent[]>(cacheKey(client, "agents"));
    if (kept?.length) agents = kept;
  }
  const list = useSyncExternalStore(subscribe, () => agents, () => agents);
  useEffect(() => {
    void loadAgents(client, api);
    // a Settings change made them old: ask again
    const stop = watch(cacheKey(client, "agents"), () => void loadAgents(client, api));
    if (!everyMs) return stop;
    const timer = window.setInterval(() => void loadAgents(client, api), everyMs);
    return () => {
      stop();
      window.clearInterval(timer);
    };
  }, [client, api, everyMs]);
  return list;
}

/** The agent a session belongs to, by its `agent` (or profile); Gary when it is not known. */
export function agentOf(list: Agent[], id: string | null | undefined): Agent {
  const key = !id || id === "default" ? "gary" : id;
  return list.find((a) => a.id === key) ?? (key === "gary" ? (list.find((a) => a.id === "gary") ?? GARY) : { ...GARY, id: key, name: key });
}
