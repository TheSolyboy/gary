/** The mark at the left of a chat's row, in every list (lib/marks.ts). */

import { markLabel, type Mark } from "../lib/marks";
import { part } from "../lib/parts";

export function ChatMark({ mark, waitingOn }: { mark: Mark; waitingOn?: string | null }) {
  const label = markLabel(mark, waitingOn);
  return (
    <b
      className={`st${mark ? ` ${mark}` : ""}`}
      {...part("session-mark")}
      data-mark={mark || undefined}
      data-testid="chat-mark"
      {...(label ? { role: "img", "aria-label": label, title: label } : { "aria-hidden": true })}
    />
  );
}
