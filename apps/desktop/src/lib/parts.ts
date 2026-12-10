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
  screen: "The screen shown (with one of the screen-* names below).",
  "screen-home": "Home.",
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
  heading: "Home's big greeting.",
  sessions: "The list of chats beside a chat.",
  session: "One chat in that list.",
  "new-chat": "The New chat button.",
  transcript: "A chat's messages, scrolling.",
  message: "One message, from either side.",
  "message-user": "Your message.",
  "message-gary": "Gary's answer (the portrait and the words).",
  bubble: "The bubble your words are in.",
  avatar: "Gary's portrait beside an answer.",
  "tool-group": "A run of tool calls, in one panel.",
  tool: "One tool call's row.",
  code: "A code block.",
  composer: "Where you write: the box, the pickers and the buttons (a chat's, and Home's).",
  "composer-input": "The text box.",
  "composer-send": "Send.",
  "composer-stop": "Stop, while Gary works.",
  "composer-mic": "Talk with Gary (voice mode).",
  "composer-attach": "Attach a file.",
  picker: "The agent, model and effort pickers.",
  "side-panel": "The column beside a chat: context, the session, processes, tools.",
  card: "A panel of glass on a screen.",
  palette: "Ctrl K: go to a screen or a session.",
  menu: "A menu that pops up (the pickers', a session's).",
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
