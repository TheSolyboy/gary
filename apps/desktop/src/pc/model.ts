/** What the app's shell says about this PC (src-tauri/src/pc.rs, gary-pc's `View`). */

export interface Folder {
  path: string;
  write: boolean;
}

/** How much is asked about (gary-pc's `Mode`). */
export type Mode = "ask" | "auto" | "skip";

export interface Rules {
  folders: Folder[];
  commands: string[];
  remote_answers: boolean;
}

export type Remember = { command: string } | { folder: Folder };

export interface Question {
  id: string;
  tool: string;
  what: string;
  folder: string | null;
  content: string | null;
  bytes: number | null;
  replaces: boolean;
  why: string;
  chat: string;
  remember: Remember | null;
  /** No other app can answer it. */
  here: boolean;
  until: number;
}

export interface LogEntry {
  at: number;
  chat: string;
  tool: string;
  what: string;
  how: string;
  failed: boolean;
}

export type Link =
  | { state: "unpaired" | "off" | "connecting" | "online" }
  | { state: "pairing"; code: string }
  | { state: "offline"; why: string };

export interface View {
  link: Link;
  on: boolean;
  server: string;
  name: string;
  mode: Mode;
  rules: Rules;
  questions: Question[];
  running: { what: string; chat: string }[];
  log: LogEntry[];
  gary: string | null;
  system: "windows" | "macos" | "linux";
  /** What this computer is called. */
  computer: string | null;
  tray: boolean;
}

/** The shell's commands, so the window can be tried without one. */
export interface Shell {
  view(): Promise<View>;
  pair(name: string): Promise<void>;
  unpair(): Promise<void>;
  on(on: boolean): Promise<void>;
  rules(rules: Rules): Promise<void>;
  mode(mode: Mode): Promise<void>;
  answer(id: string, yes: boolean, always: boolean): Promise<void>;
  stop(): Promise<void>;
  pickFolder(): Promise<string | null>;
  /** Called when something changed; returns the way to stop listening. */
  listen(changed: () => void): Promise<() => void>;
}

export const SYSTEM_NAMES = { windows: "Windows PC", macos: "Mac", linux: "Linux PC" } as const;

export const MODES: { mode: Mode; name: string; text: string }[] = [
  { mode: "ask", name: "Ask", text: "What is on the lists below runs. Everything else waits for your yes." },
  {
    mode: "auto",
    name: "Auto",
    text:
      "Commands and files go straight through. He asks when something plainly touches keys or saved passwords, can wipe " +
      "a disk, your home folder or the system, or touches Gary's own settings here. This reads what a command says. A " +
      "script or a command written another way can get past it, so it guards against accidents, not against someone who means harm.",
  },
  { mode: "skip", name: "Dangerously skip permissions", text: "Nothing is asked about, whatever it is." },
];

export function stateLine(view: View): string {
  switch (view.link.state) {
    case "unpaired":
      return "Not paired. Gary cannot do anything here.";
    case "pairing":
      return "Waiting for the code to be typed in Gary.";
    case "off":
      return "Off. Gary cannot do anything here.";
    case "connecting":
      return "Connecting to Gary.";
    case "online":
      return `On. Gary knows this PC as ${view.name}.`;
    case "offline":
      return `${view.link.why} Trying again.`;
  }
}

export function questionTitle(question: Question): string {
  switch (question.tool) {
    case "pc_run":
      return "Gary wants to run a command";
    case "pc_read":
      return "Gary wants to read a file";
    case "pc_write":
      return question.replaces ? "Gary wants to replace a file" : "Gary wants to create a file";
    default:
      return "Gary wants to see what is in a folder";
  }
}

export function rememberLabel(remember: Remember): string {
  if ("command" in remember) return "Always allow this exact command";
  const what = remember.folder.write ? "Always let him read and write in" : "Always let him read in";
  return `${what} ${remember.folder.path}`;
}

const HOW: Record<string, string> = {
  list: "on the list",
  auto: "auto",
  skip: "permissions skipped",
  yes: "you said yes",
  no: "you said no",
  "app-yes": "yes from another app",
  "app-no": "no from another app",
  refused: "refused",
  unanswered: "nobody answered",
  stopped: "stopped",
};

export function howLabel(entry: LogEntry): string {
  const how = HOW[entry.how] ?? entry.how;
  const done = ["list", "auto", "skip", "yes", "app-yes"].includes(entry.how);
  return done && entry.failed ? `${how}, failed` : how;
}

export function toolLabel(tool: string): string {
  return { pc_run: "ran", pc_read: "read", pc_write: "wrote", pc_list: "listed" }[tool] ?? tool;
}

export function minutesLeft(until: number, now: number): string {
  const left = Math.max(0, until - Math.floor(now / 1000));
  return left >= 60 ? `${Math.ceil(left / 60)} min left` : `${left} s left`;
}
