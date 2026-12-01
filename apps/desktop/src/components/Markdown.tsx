/** Gary's answers as markdown, with highlighted code blocks. Raw HTML is never rendered. */

import { memo, useState } from "react";
import type { ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import remarkGfm from "remark-gfm";
import { Icon } from "./Icons";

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
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text(children).replace(/\n$/, ""));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      /* the clipboard can be off limits; nothing to do */
    }
  };
  return (
    <div className="codeblock">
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
