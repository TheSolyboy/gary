/** The owner's PCs that let Gary run commands and reach files on them (docs/design/pc.md). What
 * he may do there is set on each PC, never here. */

import type { GaryClient } from "./api";
import { isTauri } from "./settings";

export const PCS_API = 41;

export interface PcInfo {
  id: string;
  name: string;
  os: string;
  online: boolean;
  default: boolean;
  paired_at: number;
}

export interface PcState {
  nodes: PcInfo[];
  pairing: { id: string; name: string; os: string; expires_in: number }[];
}

const at = (id: string) => `/v1/nodes/${encodeURIComponent(id)}`;

export const listPcs = (client: GaryClient) => client.request<PcState>("GET", "/v1/nodes");
export const confirmPc = (client: GaryClient, id: string, code: string) =>
  client.request<PcState>("POST", `${at(id)}/confirm`, { code });
export const makeDefault = (client: GaryClient, id: string, on: boolean) =>
  client.request<PcState>("PATCH", at(id), { default: on });
export const removePc = (client: GaryClient, id: string) => client.request<PcState>("DELETE", at(id));

const SYSTEMS: Record<string, string> = { windows: "Windows", macos: "macOS", linux: "Linux" };

/** `here`: the id of the PC this app runs on, when it knows. */
export function pcLine(pc: PcInfo, here: string | null = null): string {
  return `${pc.id === here ? "This PC, " : ""}${SYSTEMS[pc.os] ?? pc.os}, ${pc.online ? "online" : "offline"}`;
}

/** The id of the PC this app runs on, while it is paired and on. */
export async function thisPc(): Promise<string | null> {
  if (!isTauri()) return null;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    return await invoke<string | null>("pc_node");
  } catch {
    return null;
  }
}

export type PcMode = "ask" | "auto" | "skip";

export const PC_MODES: Record<PcMode, string> = {
  ask: "Gary asks on this PC before he does what is not on its lists.",
  auto: "This PC is in Auto: Gary rarely asks there.",
  skip: "Permissions are skipped on this PC: Gary can do anything there without asking.",
};

/** How much this PC asks about, only to show it: the page cannot change it. */
export async function thisPcMode(): Promise<PcMode | null> {
  if (!isTauri()) return null;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    return await invoke<PcMode | null>("pc_mode");
  } catch {
    return null;
  }
}

/** Open the window with this PC's rules and questions. The page cannot reach into it. */
export async function openPcWindow(): Promise<void> {
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("pc_open");
}
