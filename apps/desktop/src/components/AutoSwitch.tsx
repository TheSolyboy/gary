/**
 * The composer's switch for one message of an Auto chat: Auto (the fast model decides), Smart
 * (the smart model answers this one) or Fast (the fast model answers it itself, a hand-over is
 * refused). It goes back to Auto after the message is sent; `/smart` and `/fast` in the box do
 * the same.
 */

import { PICKS } from "../lib/auto";
import { part } from "../lib/parts";

export function AutoSwitch({
  pick,
  onPick,
  disabled,
}: {
  pick: "auto" | "smart" | "fast";
  onPick: (pick: "auto" | "smart" | "fast") => void;
  disabled?: boolean;
}) {
  return (
    <div
      className="seg sm auto-switch"
      role="radiogroup"
      aria-label="Who answers the next message"
      data-testid="auto-switch"
      data-pick={pick}
      title="Who answers the next message. It goes back to Auto after you send."
    >
      {PICKS.map((choice) => (
        <button
          key={choice.value}
          type="button"
          {...part("button")}
          role="radio"
          // the chosen one is styled by aria-checked alone: with `.on` too, the pointer over it
          // gave it the dark label of a white segment, on this orange one
          aria-checked={pick === choice.value}
          disabled={disabled}
          title={choice.hint}
          // the box keeps the focus, so a phone's keyboard stays up
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => onPick(choice.value)}
          data-testid={`auto-pick-${choice.value}`}
        >
          {choice.label}
        </button>
      ))}
    </div>
  );
}
