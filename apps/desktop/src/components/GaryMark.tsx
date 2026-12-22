/** The mark on a session Gary made: a small, still Quiff. */

import type { QuiffState } from "../lib/quiff";
import { Quiff } from "./Quiff";

const STILL: QuiffState[] = ["idle"];

export function GaryMark({ label = "Gary made this session" }: { label?: string }) {
  return (
    <span className="gmark" title={label} data-testid="gary-mark">
      <Quiff state="idle" size="compact" scale={1} still states={STILL} title={label} />
    </span>
  );
}
