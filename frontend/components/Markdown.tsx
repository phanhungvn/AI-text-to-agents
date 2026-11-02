"use client";

import { memo, useMemo, useState, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Components } from "react-markdown";

import { IconCheck, IconCopy } from "@/components/Icons";
import { highlight, languageFromClassName } from "@/lib/highlight";
import { cn } from "@/lib/utils";

function nodeText(node: ReactNode): string {
  if (node == null || node === false) return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(nodeText).join("");
  if (typeof node === "object" && "props" in node) {
    return nodeText((node as { props?: { children?: ReactNode } }).props?.children);
  }
  return "";
}

function CodeBlock({ code, language }: { code: string; language: string | null }) {
  const [copied, setCopied] = useState(false);
  const { html, label } = useMemo(() => highlight(code, language), [code, language]);
  const lineCount = code.split("\n").length;
  const scrollable = lineCount > 14;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="code-block my-3">
      <div className="code-block-head">
        <span className="font-mono text-[0.7rem] uppercase tracking-wider text-faint">
          {label}
        </span>
        <button
          type="button"
          onClick={copy}
          className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-[0.7rem] font-medium text-muted hover:bg-elevated hover:text-ink"
          aria-label={copied ? "Đã sao chép" : "Sao chép đoạn mã"}
        >
          {copied ? <IconCheck size={13} /> : <IconCopy size={13} />}
          {copied ? "Đã sao chép" : "Sao chép"}
        </button>
      </div>
      <pre
        className={cn(
          "scroll-slim overflow-x-auto px-4 py-3 font-mono text-[0.8125rem] leading-relaxed",
          scrollable && "max-h-[22rem] overflow-y-auto",
        )}
      >
        <code className="hljs" dangerouslySetInnerHTML={{ __html: html }} />
      </pre>
    </div>
  );
}

export interface MarkdownProps {
  content: string;
  className?: string;
}

const components: Components = {
  // The `code` renderer owns block chrome (and highlights); `pre` is unwrapped
  // so our block markup is not nested inside a second <pre>.
  pre: ({ children }) => <>{children}</>,
  code: ({ className, children }) => {
    const text = nodeText(children).replace(/\n$/, "");
    const language = languageFromClassName(typeof className === "string" ? className : undefined);
    const multiline = text.includes("\n");
    if (!language && !multiline) {
      return (
        <code className={cn("font-mono", className)}>{text}</code>
      );
    }
    return <CodeBlock code={text} language={language} />;
  },
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer noopener">
      {children}
    </a>
  ),
  table: ({ children }) => (
    <div className="scroll-slim -mx-1 overflow-x-auto px-1 py-1">
      <table>{children}</table>
    </div>
  ),
};

export const Markdown = memo(function MarkdownView({ content, className }: MarkdownProps) {
  return (
    <div className={cn("prose-studio", className)}>
      <ReactMarkdown components={components} remarkPlugins={[remarkGfm]}>
        {content}
      </ReactMarkdown>
    </div>
  );
});
