/** Gary's answers as markdown, with highlighted code blocks. Raw HTML is never rendered. */

import { memo, useRef, useState } from "react";
import type { MouseEvent, ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import remarkGfm from "remark-gfm";
import { SWEEP, pixelSweep } from "../lib/sweep";
import { Icon } from "./Icons";
import { part } from "../lib/parts";

function text(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(text).join("");
  if (node && typeof node === "object" && "props" in node) {
    return text((node as { props: { children?: ReactNode } }).props.children);
  }
  return "";
}

function CodeBlock({ language, children }: { language: string; children: ReactNode }) {
  const [copied, setCopied] = useState(false);
  const copy = async (event: MouseEvent<HTMLButtonElement>) => {
    const button = event.currentTarget;
    try {
      await navigator.clipboard.writeText(text(children).replace(/\n$/, ""));
      setCopied(true);
      pixelSweep(button, SWEEP.ok, 480);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      /* the clipboard can be off limits; nothing to do */
    }
  };
  return (
    <div className="codeblock" {...part("code")}>
      <header>
        <span>{language || "text"}</span>
        <button onClick={copy} aria-label="Copy code">
          <Icon name={copied ? "check" : "copy"} small />
          {copied ? "Copied" : "Copy"}
        </button>
      </header>
      <pre>{children}</pre>
    </div>
  );
}

/** A quote (often a message drafted for the owner to send), with a button that copies its text
 * as it reads: paragraphs and line breaks kept, no markdown. */
function Quote({ children }: { children: ReactNode }) {
  const body = useRef<HTMLDivElement>(null);
  const [copied, setCopied] = useState(false);
  const copy = async (event: MouseEvent<HTMLButtonElement>) => {
    const button = event.currentTarget;
    try {
      await navigator.clipboard.writeText((body.current?.innerText ?? "").trim());
      setCopied(true);
      pixelSweep(button, SWEEP.ok, 480);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      /* the clipboard can be off limits; nothing to do */
    }
  };
  return (
    <blockquote className="quote">
      <div ref={body}>{children}</div>
      <button className="quote-copy" onClick={copy} aria-label="Copy quote" data-testid="quote-copy">
        <Icon name={copied ? "check" : "copy"} small />
        {copied ? "Copied" : "Copy"}
      </button>
    </blockquote>
  );
}

export const Markdown = memo(function Markdown({ source }: { source: string }) {
  return (
    <div className="md">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[[rehypeHighlight, { detect: false, ignoreMissing: true }]]}
        components={{
          pre({ children }) {
            const child = Array.isArray(children) ? children[0] : children;
            const className =
              (child as { props?: { className?: string } })?.props?.className ?? "";
            const language = /language-([\w+-]+)/.exec(className)?.[1] ?? "";
            return <CodeBlock language={language}>{children}</CodeBlock>;
          },
          blockquote({ children }) {
            return <Quote>{children}</Quote>;
          },
          a({ href, children }) {
            return (
              <a href={href} target="_blank" rel="noreferrer">
                {children}
              </a>
            );
          },
        }}
      >
        {source}
      </ReactMarkdown>
    </div>
  );
});
