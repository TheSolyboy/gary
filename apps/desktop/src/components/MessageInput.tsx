/**
 * The text box of a composer (the chat's and Home's). A textarea everywhere except a phone's
 * browser: there Safari's long-press menu offers Paste only for text in a textarea, never for a
 * picture on the clipboard, so the box is a contenteditable instead, which does offer it, and a
 * pasted picture becomes an attachment. Text is kept plain either way.
 */

import { useLayoutEffect, useRef, type KeyboardEvent, type RefObject } from "react";
import { WEB } from "../lib/target";
import { autoGrow } from "../lib/hooks";
import { pastedFiles, touchScreen } from "./Attachments";

interface Props {
  value: string;
  onChange: (value: string) => void;
  onKeyDown?: (event: KeyboardEvent<HTMLElement>) => void;
  /** Files pasted into the box; without it a paste of files is left to the browser. */
  onFiles?: (files: File[]) => void;
  placeholder: string;
  ariaLabel: string;
  rows?: number;
  /** The textarea, for callers that size it themselves (null in the contenteditable). */
  boxRef?: RefObject<HTMLTextAreaElement | null>;
}

export function MessageInput(props: Props) {
  return WEB && touchScreen() ? <RichInput {...props} /> : <PlainInput {...props} />;
}

function PlainInput({ value, onChange, onKeyDown, onFiles, placeholder, ariaLabel, rows = 1, boxRef }: Props) {
  return (
    <textarea
      ref={boxRef}
      rows={rows}
      value={value}
      placeholder={placeholder}
      aria-label={ariaLabel}
      onChange={(e) => {
        onChange(e.target.value);
        autoGrow(e.target);
      }}
      onKeyDown={onKeyDown}
      onPaste={(e) => {
        if (!onFiles) return;
        const files = pastedFiles(e.clipboardData);
        if (!files.length) return;
        e.preventDefault();
        onFiles(files);
      }}
    />
  );
}

/** The text in a contenteditable as the user sees it, without the newline a browser may keep
 * at the end. */
function textOf(el: HTMLElement): string {
  const text = el.innerText.replace(/\r/g, "");
  return text === "\n" ? "" : text.replace(/\n$/, "");
}

function RichInput({ value, onChange, onKeyDown, onFiles, placeholder, ariaLabel, rows = 1 }: Props) {
  const box = useRef<HTMLDivElement>(null);
  // a value set from outside (a draft coming back, cleared after Send) is put in; what was
  // typed is already there, and writing it again would move the caret to the start
  useLayoutEffect(() => {
    const el = box.current;
    if (el && textOf(el) !== value) el.innerText = value;
  }, [value]);
  return (
    <div
      ref={box}
      className={`rich-input${rows > 1 ? " tall" : ""}`}
      contentEditable
      suppressContentEditableWarning
      role="textbox"
      aria-multiline="true"
      aria-label={ariaLabel}
      data-placeholder={placeholder}
      data-empty={value ? "0" : "1"}
      data-testid="rich-input"
      onInput={(e) => onChange(textOf(e.currentTarget))}
      onKeyDown={onKeyDown}
      onPaste={(e) => {
        const files = pastedFiles(e.clipboardData);
        e.preventDefault();
        if (files.length) {
          onFiles?.(files);
          return;
        }
        // text only, never the formatting of where it came from
        document.execCommand("insertText", false, e.clipboardData.getData("text/plain"));
      }}
      onDrop={(e) => e.preventDefault()}
    />
  );
}
