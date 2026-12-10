/**
 * The text box of a composer (the chat's and Home's). A textarea everywhere except a phone's
 * browser: there Safari's long-press menu offers Paste only for text in a textarea, never for a
 * picture on the clipboard, so the box is a contenteditable instead, which does offer it, and a
 * pasted picture becomes an attachment. Text is kept plain either way.
 *
 * Two things are drawn on top of the plain text. A link that is typed or pasted turns blue, so
 * it is plain that Gary reads it as a link. And "/" as the first character opens a menu of the
 * app's commands and the installed skills, filtered while the name is typed: "/name" loads that
 * skill before the message (the daemon does that, the same for every client).
 */

import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type RefObject,
} from "react";
import { WEB } from "../lib/target";
import { autoGrow } from "../lib/hooks";
import { useGary } from "../lib/context";
import { linkPieces, linkSpans, slashQuery, slashRows, type SlashRow } from "../lib/compose";
import { pastedFiles, touchScreen } from "./Attachments";
import { Icon } from "./Icons";
import { part } from "../lib/parts";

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
  /** The app's own commands for the menu under "/" (the caller runs them when one is sent).
   * Skills are added to them here. */
  commands?: SlashRow[];
  /** The menu opens above the box (the chat) or under it (Home). */
  menu?: "up" | "down";
}

interface BoxProps extends Props {
  onKeyDown: (event: KeyboardEvent<HTMLElement>) => void;
}

export function MessageInput(props: Props) {
  const { value, onChange, commands, menu = "up" } = props;
  const { client } = useGary();
  const wrap = useRef<HTMLDivElement>(null);
  const query = slashQuery(value);
  const [skills, setSkills] = useState<SlashRow[] | null>(null);
  const [picked, setPicked] = useState(0);
  // Esc closes the menu for what is typed now; typing on opens it again
  const [closedFor, setClosedFor] = useState<string | null>(null);

  // the skills are read when the menu first opens, and again each time it opens after that
  const open = query !== null;
  useEffect(() => {
    if (!open) return;
    let alive = true;
    client
      .skills()
      .then((found) => {
        if (!alive) return;
        setSkills(found.skills.map((s) => ({ name: s.name, about: s.description, kind: "skill" as const })));
      })
      .catch(() => {
        if (alive) setSkills((had) => had ?? []);
      });
    return () => {
      alive = false;
    };
  }, [open, client]);

  const rows = useMemo(
    () => (query === null ? [] : slashRows(query, commands ?? [], skills ?? [])),
    [query, commands, skills],
  );
  const shown = query !== null && closedFor !== value;
  const at = Math.min(picked, Math.max(rows.length - 1, 0));
  useEffect(() => setPicked(0), [query]);

  const focus = () => {
    wrap.current?.querySelector<HTMLElement>("textarea, .rich-input")?.focus();
  };
  const choose = (row: SlashRow) => {
    // the box keeps the focus, and the caret ends up after the name (a textarea puts it there
    // when its value is set; the contenteditable does it where it takes the new text)
    onChange(`/${row.name} `);
    focus();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (shown && !event.nativeEvent.isComposing) {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        setClosedFor(value);
        return;
      }
      if (rows.length) {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault();
          const step = event.key === "ArrowDown" ? 1 : -1;
          setPicked((at + step + rows.length) % rows.length);
          return;
        }
        if (event.key === "Tab" || (event.key === "Enter" && !event.shiftKey)) {
          // Enter on a name that is already typed in full sends it; otherwise it fills it in
          const row = rows[at];
          if (event.key === "Tab" || row.name.toLowerCase() !== query) {
            event.preventDefault();
            choose(row);
            return;
          }
        }
      }
    }
    props.onKeyDown?.(event);
  };

  // the picked row stays in view while the arrow keys move through a long list
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    list.current?.querySelector(".on")?.scrollIntoView({ block: "nearest" });
  }, [at, shown]);

  const Box = WEB && touchScreen() ? RichInput : PlainInput;
  return (
    <div className="minput" ref={wrap}>
      <Box {...props} onKeyDown={onKeyDown} />
      {shown && (
        <div
          ref={list}
          className={`pop slash-menu ${menu}`}
          role="listbox"
          aria-label="Commands and skills"
          data-testid="slash-menu"
        >
          {rows.map((row, index) => (
            <button
              key={`${row.kind}:${row.name}`}
              type="button"
              role="option"
              aria-selected={index === at}
              className={index === at ? "on" : undefined}
              data-testid="slash-row"
              // the box keeps the focus (and a phone its keyboard)
              onMouseDown={(e) => e.preventDefault()}
              onMouseEnter={() => setPicked(index)}
              onClick={() => choose(row)}
            >
              <Icon name={row.kind === "skill" ? "skills" : "terminal"} small />
              <span className="mono">/{row.name}</span>
              <span className="about">{row.about}</span>
            </button>
          ))}
          {!rows.length && (
            <div className="none" data-testid="slash-none">
              {skills === null ? "Looking for skills…" : `Nothing is named /${query}.`}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function caretToEnd(el: HTMLElement | null) {
  if (!el) return;
  const range = document.createRange();
  range.selectNodeContents(el);
  range.collapse(false);
  const selection = window.getSelection();
  selection?.removeAllRanges();
  selection?.addRange(range);
}

function PlainInput({ value, onChange, onKeyDown, onFiles, placeholder, ariaLabel, rows = 1, boxRef }: BoxProps) {
  const own = useRef<HTMLTextAreaElement>(null);
  const box = boxRef ?? own;
  const mirror = useRef<HTMLDivElement>(null);
  // The links, drawn blue behind the box: a textarea can't colour part of its text, so while
  // there is a link in it its own text is clear and this copy, laid out the same, shows through
  const pieces = useMemo(() => (linkSpans(value).length ? linkPieces(value) : null), [value]);
  const follow = () => {
    const from = box.current;
    const to = mirror.current;
    if (!from || !to) return;
    // the same width as the text has in the box (a scrollbar takes some of it), the same place
    to.style.width = `${from.clientWidth}px`;
    to.style.height = `${from.clientHeight}px`;
    to.scrollTop = from.scrollTop;
  };
  useLayoutEffect(follow);
  return (
    <>
      {pieces && (
        <div className="mirror" ref={mirror} aria-hidden="true" data-testid="input-mirror">
          {pieces.map((piece, index) =>
            piece.link ? (
              <span key={index} className="typed-link" data-testid="typed-link">
                {piece.text}
              </span>
            ) : (
              piece.text
            ),
          )}
          {/* a last empty line has a height in the box, so it gets one here too */}
          {"​"}
        </div>
      )}
      <textarea
        {...part("composer-input")}
        ref={box}
        rows={rows}
        value={value}
        placeholder={placeholder}
        aria-label={ariaLabel}
        className={pieces ? "has-links" : undefined}
        onChange={(e) => {
          onChange(e.target.value);
          autoGrow(e.target);
        }}
        onScroll={follow}
        onKeyDown={onKeyDown}
        onPaste={(e) => {
          if (!onFiles) return;
          const files = pastedFiles(e.clipboardData);
          if (!files.length) return;
          e.preventDefault();
          onFiles(files);
        }}
      />
    </>
  );
}

/** The text in a contenteditable as the user sees it, without the newline a browser may keep
 * at the end. */
function textOf(el: HTMLElement): string {
  const text = el.innerText.replace(/\r/g, "");
  return text === "\n" ? "" : text.replace(/\n$/, "");
}

const LINK_HIGHLIGHT = "gary-typed-link";

/** The links in a contenteditable, coloured without touching its text: the browser paints the
 * ranges (the CSS Custom Highlight API). A browser without it shows the text as it was. */
function paintLinks(el: HTMLElement | null) {
  const highlights = (globalThis.CSS as (typeof CSS & { highlights?: Map<string, unknown> }) | undefined)?.highlights;
  const Paint = (globalThis as { Highlight?: new (...ranges: Range[]) => unknown }).Highlight;
  if (!highlights || !Paint) return;
  const ranges: Range[] = [];
  if (el) {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      for (const span of linkSpans(node.nodeValue ?? "")) {
        const range = document.createRange();
        range.setStart(node, span.start);
        range.setEnd(node, span.end);
        ranges.push(range);
      }
    }
  }
  if (ranges.length) highlights.set(LINK_HIGHLIGHT, new Paint(...ranges));
  else highlights.delete(LINK_HIGHLIGHT);
}

function RichInput({ value, onChange, onKeyDown, onFiles, placeholder, ariaLabel, rows = 1 }: BoxProps) {
  const box = useRef<HTMLDivElement>(null);
  // a value set from outside (a draft coming back, cleared after Send) is put in; what was
  // typed is already there, and writing it again would move the caret to the start
  useLayoutEffect(() => {
    const el = box.current;
    if (el && textOf(el) !== value) {
      el.innerText = value;
      // text put in while it is being typed in (a name picked from the menu): go on after it
      if (document.activeElement === el) caretToEnd(el);
    }
    paintLinks(el);
  }, [value]);
  useEffect(() => () => paintLinks(null), []);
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
