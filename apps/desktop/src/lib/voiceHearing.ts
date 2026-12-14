/**
 * Settings > Voice, how Gary hears you (API 31, voice round four): the speech to text model, the
 * key terms (words it is told to expect, sent with every clip) and kept recordings. The phone has
 * the same words and rules in GaryKit's VoiceHearing.swift; the two must not drift.
 */

/** Key terms as he types them: separated by commas or lines, each trimmed, each once. */
export function keyTerms(text: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const piece of text.split(/[,\n]/)) {
    const term = piece.split(/\s+/).filter(Boolean).join(" ");
    const key = term.toLocaleLowerCase();
    if (!term || seen.has(key)) continue;
    seen.add(key);
    out.push(term);
  }
  return out;
}

/** Key terms as the field shows them. */
export function keyTermsText(terms: readonly string[]): string {
  return terms.join(", ");
}

/** The line under the key terms: what they are for, what Gary adds by itself, and the cost. */
export function keyTermsHint(auto: readonly string[]): string {
  const also = auto.length ? ` Gary also sends ${auto.join(", ")} by itself.` : "";
  return `Names and words to hear right, such as a place or a person. Separate them with commas.${also} ElevenLabs charges 20% more for a clip with key terms.`;
}

/** The line under the speech to text model. */
export function hearingModelHint(model: string): string {
  if (model === "scribe_v2") {
    return "The default. On real recordings of spoken Norwegian from a phone it got the words right where Scribe v3 did not.";
  }
  if (model === "scribe_v3") return "ElevenLabs' newest. On spoken Norwegian from a phone it heard more words wrong than Scribe v2.";
  return "A model set in Gary's config.";
}

/** A model's name as the picker shows it: scribe_v2 is "Scribe v2". */
export function hearingModelName(model: string): string {
  const found = /^scribe_v(\d+)$/.exec(model);
  return found ? `Scribe v${found[1]}` : model;
}

export const KEEP_CLIPS_LABEL = "Keep my recordings on Gary";
export const KEEP_CLIPS_HINT =
  "For finding faults: your last 20 spoken clips and what they were heard as are kept in this Gary's home (cache/voice-clips), nowhere else. Turning it off deletes them.";
