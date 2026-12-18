/** Forking a chat from one of Gary's answers (docs/design/fork.md, API 34). */
import { groupBlocks } from "../components/Transcript";
import type { StoredMessage } from "./api";
import { fromMessages, type Item } from "./transcript";

/** The stored message a fork from these items starts at: the last answer among them. */
export function forkPoint(items: Item[]): number | null {
  for (let i = items.length - 1; i >= 0; i -= 1) {
    const item = items[i];
    if (item.kind === "text" && item.forkAt !== undefined) return item.forkAt;
  }
  return null;
}

/** Whether a block of Gary's can be forked from: it has words of his. */
export function canFork(items: Item[]): boolean {
  return items.some((item) => item.kind === "text" && item.text.trim() !== "");
}

/** The index in `messages` of the answer that ends Gary's `ordinal`-th block (counted from 0)
 * as the stored chat draws it, or null. A live transcript draws the same blocks in the same
 * order, so the block a person pressed on is found again in what is stored. */
export function forkIndex(messages: StoredMessage[], ordinal: number): number | null {
  const garys = groupBlocks(fromMessages(messages).items).filter((block) => block.user === undefined);
  const block = garys[ordinal];
  return block ? forkPoint(block.items) : null;
}
