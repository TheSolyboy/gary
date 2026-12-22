/**
 * The named parts a theme's stylesheet hangs on (docs/themes.md, "Named parts"): a stable list,
 * written in the app as `data-part` attributes (several names on one element, separated by
 * spaces), selected in a theme as `[data-part~="composer"]`. Class names stay private and can
 * change with any release; these do not without a note in the docs. `lib/parts.test.ts` checks
 * that this list, the table in docs/themes.md and the names written in the app are the same.
 */

export const PARTS = {
  window: "The whole window: the rail, the screen shown and the bottom bar.",
  backdrop: "The ground behind everything: the dithered light and the background picture.",
  nav: "The rail of screens on the left (a wide window).",
  "nav-item": "One screen's button in the rail or in the bottom bar.",
  tabbar: "The bar of screens at the bottom (a narrow window or a phone).",
  topbar: "The bar at the top of a screen: where you are, the server, search.",
  server: "The server and whether it answers, in the top bar.",
  screen: "The screen shown (with one of the screen-* names below).",
  "screen-home": "Home.",
  "screen-orchestrators": "Orchestrators: the list of them, a conversation (a chat too), and its sessions.",
  "screen-gary": "The same screen by its older name.",
  "screen-chat": "A chat.",
  "screen-jobs": "Jobs.",
  "screen-skills": "Skills.",
  "screen-learning": "Learning.",
  "screen-memory": "Memory.",
  "screen-artifacts": "Artifacts.",
  "screen-vault": "The Vault (wears no stylesheet: only the theme's colours).",
  "screen-computer": "Gary's computer.",
  "screen-themes": "Themes.",
  "screen-settings": "Settings (wears no stylesheet: only the theme's colours).",
  "home-columns": "Home's two columns: the composer with what is under it, and the side panel.",
  heading: "Home's big question.",
  greeting: "Home's small hello above it.",
  "home-actions": "Home's quick actions under its composer.",
  "home-memory": "Home's band about memory.",
  "chat-columns": "A chat's columns, side by side: the list of chats, the chat, the side panel.",
  sessions: "The list of chats beside a chat.",
  session: "One chat in that list, or one of an orchestrator's sessions in its panel.",
  "session-mark": "The mark at the left of a chat's row: waiting, working, finished and not seen, an error.",
  "new-chat": "The New chat button.",
  transcript: "A chat's messages, scrolling.",
  message: "One message, from either side.",
  "message-user": "Your message.",
  "message-gary": "Gary's answer (the portrait and the words).",
  "message-head": "The name and the model above an answer.",
  bubble: "The bubble your words are in.",
  avatar: "Gary's portrait beside an answer.",
  orchestrators: "The list of orchestrators beside a conversation.",
  orchestrator: "One orchestrator in that list.",
  "gary-head": "The top of an orchestrator's conversation: Gary, its name and what its sessions need.",
  "gary-sessions": "An orchestrator's sessions on the right, by state.",
  "session-artifacts": "The artifacts those sessions made, over them.",
  "session-cards": "What an orchestrator sent to its sessions, or what came back from them, in its conversation.",
  live: "Gary at work, under the newest answer: the mascot and what he is doing.",
  "tool-group": "A run of tool calls, in one panel.",
  tool: "One tool call's row.",
  code: "A code block.",
  composer: "Where you write: the box, the pickers and the buttons (a chat's, and Home's).",
  "composer-input": "The text box.",
  "composer-send": "Send.",
  "composer-stop": "Stop, while Gary works.",
  "composer-mic": "Talk with Gary (voice mode).",
  "composer-attach": "Attach a file.",
  voice: "Voice mode's panel, in the composer's place: the visualizer, the captions, End.",
  picker: "The agent, model and effort pickers.",
  "side-panel": "The column beside a chat (context, the session, processes, tools) and Home's (usage, agents).",
  card: "A panel of glass on a screen.",
  "section-heading": "A section's heading row (its title, its filters, a link).",
  table: "A table of rows (recent sessions, jobs).",
  palette: "Ctrl K: go to a screen or a session.",
  menu: "A menu that pops up (the pickers', a session's).",
  dialog: "A dialog over the window (a new orchestrator, its settings).",
  button: "Any button of the app's kinds below.",
  "button-primary": "The main action of a place (New chat, Send, Use, Save).",
  "button-danger": "An action that removes or stops something.",
  "button-icon": "A button with only an icon.",
} as const;

export type PartName = keyof typeof PARTS;

/** `data-part` for an element: its names, checked by TypeScript against the list. */
export function part(...names: PartName[]): { "data-part": string } {
  return { "data-part": names.join(" ") };
}
