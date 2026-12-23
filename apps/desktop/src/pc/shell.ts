import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { Shell, View } from "./model";

export const shell: Shell = {
  view: () => invoke<View>("pc_view"),
  pair: (name) => invoke("pc_pair", { name }),
  unpair: () => invoke("pc_unpair"),
  on: (on) => invoke("pc_on", { on }),
  rules: (rules) => invoke("pc_rules", { rules }),
  mode: (mode) => invoke("pc_set_mode", { mode }),
  answer: (id, yes, always) => invoke("pc_answer", { id, yes, always }),
  stop: () => invoke("pc_stop"),
  pickFolder: () => invoke<string | null>("pc_pick_folder"),
  listen: (changed) => listen("pc", changed),
};
