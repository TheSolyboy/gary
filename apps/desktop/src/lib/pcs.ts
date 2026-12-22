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

export function pcLine(pc: PcInfo): string {
  return `${SYSTEMS[pc.os] ?? pc.os}, ${pc.online ? "online" : "offline"}`;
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

/** Open the window with this PC's rules and questions. The page cannot reach into it. */
export async function openPcWindow(): Promise<void> {
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("pc_open");
}
