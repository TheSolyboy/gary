/**
 * Unsent text in a composer, kept per chat in localStorage, so leaving a chat (or the app) and
 * coming back finds what was typed. A new chat keeps one draft per agent; Home has its own.
 */

const PREFIX = "gary.draft.";

/** The key for a chat's draft: the session, or a new chat with an agent. */
export function draftKey(sessionId: string | null, agent = "gary"): string {
  return sessionId ?? `new.${agent}`;
}

export function loadDraft(key: string): string {
  try {
    return localStorage.getItem(PREFIX + key) ?? "";
  } catch {
    return "";
  }
}

/** Keep `text` as the draft; blank text removes it. */
export function saveDraft(key: string, text: string): void {
  try {
    if (text.trim()) localStorage.setItem(PREFIX + key, text);
    else localStorage.removeItem(PREFIX + key);
  } catch {
    /* storage full or off: the draft lives only while the chat is open */
  }
}
