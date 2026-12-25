/**
 * The parts of Gary that can be switched on and off, for Settings > Features.
 *
 * Add new switchable features here: one entry is one row on the Features page (name, a line
 * about it, the switch, and a link to its own Settings page when it has one). `read` takes the
 * answer of GET /v1/config and says whether it is on (undefined when this Gary is too old to
 * say, and the row is left out); `patch` is the PATCH /v1/config body that turns it on or off.
 * features.test.ts checks every entry against a real config's shape.
 */

import type { ConfigState } from "./api";

export interface Feature {
  id: string;
  name: string;
  /** One line under the name. */
  description: string;
  /** More, in a tooltip. */
  detail?: string;
  read: (config: ConfigState) => boolean | undefined;
  patch: (on: boolean) => Record<string, unknown>;
  /** When a change takes effect: after gary serve restarts, or when a terminal next starts. */
  restart?: "serve" | "terminal";
  /** The Settings page with the rest of its settings. */
  section?: string;
  /** Another feature this one only works with (Save automatically needs Memory). */
  needs?: string;
}

/** The theme marketplace Gary asks when it is on (`[themes] market`). */
export const MARKET = "https://gary-agent.space";

const channel = (config: ConfigState, name: string) =>
  config.channels?.find((c) => c.name === name)?.enabled;

export const FEATURES: Feature[] = [
  {
    id: "memory",
    name: "Memory",
    description: "Recall before answering, and keep what was said. Off keeps every memory.",
    detail: "Turning memory off stops recall and saving. Nothing in the bank is deleted.",
    read: (c) => c.memory.enabled,
    patch: (on) => ({ memory: { enabled: on } }),
    restart: "serve",
    section: "memory",
  },
  {
    id: "auto_retain",
    name: "Save to memory automatically",
    description: "Every finished turn goes into memory by itself.",
    detail: "Off: only what Gary saves on purpose (memory_retain) goes in.",
    read: (c) => c.memory.auto_retain,
    patch: (on) => ({ memory: { auto_retain: on } }),
    restart: "serve",
    section: "memory",
    needs: "memory",
  },
  {
    id: "recall_gate",
    name: "Recall gate",
    description: "Skips the memory search when a message doesn't need it.",
    detail: "Jev scores each later message in a chat; a low score answers without waiting for a search. Settings > Memory has the threshold and the recent decisions.",
    read: (c) => c.memory.gate?.enabled,
    patch: (on) => ({ memory: { gate: { enabled: on } } }),
    section: "memory",
    needs: "memory",
  },
  {
    id: "learning",
    name: "Learn from corrections",
    description: "When you correct Gary, it keeps the rule for later sessions.",
    detail: "What it learns is in the log on the Learning screen, where you can change or undo it.",
    read: (c) => c.learning?.live,
    patch: (on) => ({ learning: { live: on } }),
    section: "learning",
  },
  {
    id: "dreaming",
    name: "Dream every night",
    description: "Looks over the day's sessions and tidies lessons, skills and memory.",
    read: (c) => c.learning?.dream,
    patch: (on) => ({ learning: { dream: on } }),
    section: "learning",
  },
  {
    id: "trust",
    name: "Trust check",
    description: "Checks actions with side effects against your own words before they run.",
    detail: "Payments always ask, whether this is on or off. Off: only the approval rules apply.",
    read: (c) => c.trust?.enabled,
    patch: (on) => ({ trust: { enabled: on } }),
    section: "security",
  },
  {
    id: "vault",
    name: "Vault",
    description: "Logins, cards and secrets Gary can use without the model ever seeing them.",
    detail: "Off: Gary can't sign in with a saved login or give a secret to a command. Nothing is deleted.",
    read: (c) => (c.security ? c.security.vault : undefined),
    patch: (on) => ({ security: { vault: on } }),
    section: "security",
  },
  {
    id: "computer",
    name: "Computer",
    description: "A browser of Gary's own, in a sandbox you can watch and take over.",
    detail: "Needs Docker on the machine that runs gary serve. It can't reach this machine or your network.",
    read: (c) => (c.computer ? c.computer.enabled : undefined),
    patch: (on) => ({ computer: { enabled: on } }),
    section: "security",
  },
  {
    id: "artifacts",
    name: "Artifacts",
    description: "Pages, charts, documents and scripts Gary makes to keep, in a panel by the chat.",
    detail: "Off: Gary stops making new ones. The ones already made stay on the Artifacts page.",
    read: (c) => (c.artifacts ? c.artifacts.enabled : undefined),
    patch: (on) => ({ artifacts: { enabled: on } }),
  },
  {
    id: "review",
    name: "Review after build",
    description: "When Gary changed code, a separate reviewer checks the diff and Gary fixes what it finds.",
    detail: "Every turn that changes code in a git repo costs extra model calls: one review, and a fix turn and a new review for each round with findings. Settings > Tools has the rounds and the model.",
    read: (c) => (c.review ? c.review.enabled : undefined),
    patch: (on) => ({ review: { enabled: on } }),
    section: "tools",
  },
  {
    id: "suggestions",
    name: "Next steps as buttons",
    description: "After a task, Gary can offer the next step, like a quality check before production, as a button.",
    detail: "Off: Gary no longer has the suggest tool, and the system prompt leaves out its line.",
    read: (c) => (c.suggestions ? c.suggestions.enabled : undefined),
    patch: (on) => ({ suggestions: { enabled: on } }),
  },
  {
    id: "orchestrator",
    name: "Orchestrators",
    description: "A standing conversation about a project, which hands the work to sessions of its own.",
    detail: "Off: they are hidden everywhere, Home starts a new chat, and nothing in them reaches your phone. Nothing is deleted.",
    read: (c) => (c.orchestrator ? c.orchestrator.enabled : undefined),
    patch: (on) => ({ orchestrator: { enabled: on } }),
    section: "general",
  },
  {
    id: "sandbox",
    name: "Terminal sandbox",
    description: "Commands Gary runs can't read its keys, the Vault or its database.",
    detail: "Linux with Landlock only. Elsewhere this switch does nothing and Settings > Security says so.",
    read: (c) => (c.security ? c.security.sandbox : undefined),
    patch: (on) => ({ security: { sandbox: on } }),
    section: "security",
  },
  {
    id: "telegram",
    name: "Telegram",
    description: "Talk to Gary from Telegram.",
    read: (c) => channel(c, "telegram"),
    patch: (on) => ({ channels: { telegram: { enabled: on } } }),
    section: "channels",
  },
  {
    id: "discord",
    name: "Discord",
    description: "Talk to Gary from Discord.",
    read: (c) => channel(c, "discord"),
    patch: (on) => ({ channels: { discord: { enabled: on } } }),
    section: "channels",
  },
  {
    id: "themes_market",
    name: "Theme marketplace",
    description: "Themes other people made, listed on the Themes screen from gary-agent.space.",
    detail: "Off: the Marketplace is hidden and Gary asks the website nothing. Installed themes keep working. On uses gary-agent.space; another address is set in config.toml.",
    read: (c) => (c.themes ? c.themes.market !== "" : undefined),
    patch: (on) => ({ themes: { market: on ? MARKET : "" } }),
  },
  {
    id: "voice",
    name: "Voice",
    description: "Talk with Gary in a chat: ElevenLabs listens and speaks, Gary answers.",
    detail: "Needs an ElevenLabs API key (Settings > Voice). Speaking an answer uses ElevenLabs credits, one character a letter.",
    read: (c) => (c.voice ? c.voice.enabled : undefined),
    patch: (on) => ({ voice: { enabled: on } }),
    section: "voice",
  },
  {
    id: "web",
    name: "Web UI",
    description: "This app in a browser, served by gary serve, with the same token.",
    detail: "Turning it off signs every browser out after the restart, this page too if it is one.",
    read: (c) => c.serve?.web,
    patch: (on) => ({ serve: { web: on } }),
    restart: "serve",
  },
  {
    id: "mascot",
    name: "Mascot in the terminal",
    description: "Gary himself, drawn over the terminal's status line while a turn runs.",
    read: (c) => c.ui?.mascot,
    patch: (on) => ({ ui: { mascot: on } }),
    restart: "terminal",
  },
];

/** When a feature's change takes effect, said short. */
export function whenItApplies(feature: Pick<Feature, "restart">): string | null {
  if (feature.restart === "serve") return "takes effect after restart";
  if (feature.restart === "terminal") return "next time the terminal starts";
  return null;
}

/** A feature that cannot be on because the one it needs is off. */
export function blockedBy(feature: Feature, config: ConfigState): Feature | null {
  if (!feature.needs) return null;
  const need = FEATURES.find((f) => f.id === feature.needs);
  return need && need.read(config) === false ? need : null;
}
