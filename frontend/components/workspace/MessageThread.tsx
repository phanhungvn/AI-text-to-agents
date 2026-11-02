"use client";

import type { ReactNode } from "react";

import { IconAlert, IconSpark } from "@/components/Icons";
import { ArtifactList } from "@/components/workspace/ArtifactList";
import { Markdown } from "@/components/Markdown";
import { ToolCard } from "@/components/workspace/ToolCard";
import { Skeleton } from "@/components/ui/Skeleton";
import { formatCompact, formatDateTime } from "@/lib/format";
import type { MessageMeta } from "@/lib/api";
import { artifactsOf, toolItemFromPersisted, type ThreadItem } from "@/lib/workspace-types";
import { cn } from "@/lib/utils";

/** "GPT-4o · 812 token (ước lượng)" — only when the message carries a model label. */
function modelFootnote(meta: MessageMeta | undefined): string | null {
  const model = typeof meta?.model === "string" ? meta.model.trim() : "";
  if (model.length === 0) return null;
  const tokens = typeof meta?.tokens === "number" && Number.isFinite(meta.tokens) ? meta.tokens : null;
  if (tokens === null) return model;
  const estimated = meta?.tokens_estimated === true ? " (ước lượng)" : "";
  return `${model} · ${formatCompact(tokens)} token${estimated}`;
}

function Bubble({
  role,
  timestamp,
  footnote,
  children,
}: {
  role: "user" | "assistant" | "system";
  timestamp?: string;
  footnote?: string;
  children: ReactNode;
}) {
  const isUser = role === "user";
  return (
    <div className={cn("flex w-full animate-fade-in", isUser ? "justify-end" : "justify-start")}>
      <div
        className={cn(
          "max-w-[min(46rem,92%)] rounded-2xl border px-4 py-3 shadow-card",
          isUser
            ? "border-accent/25 bg-accent-soft text-ink"
            : role === "system"
              ? "border-dashed border-line bg-elevated text-muted"
              : "border-line bg-panel",
        )}
      >
        {role === "assistant" ? (
          <div className="mb-1.5 flex items-center gap-1.5 text-[0.68rem] font-semibold uppercase tracking-wider text-faint">
            <IconSpark size={13} className="text-accent" />
            Agent
          </div>
        ) : null}
        {children}
        {footnote ? (
          <p className="mt-1.5 text-[0.65rem] text-faint">{footnote}</p>
        ) : null}
        {timestamp ? (
          <p className="mt-1.5 text-[0.65rem] text-faint">{formatDateTime(timestamp)}</p>
        ) : null}
      </div>
    </div>
  );
}

function StatusLine({ text }: { text: string }) {
  return (
    <div
      role="status"
      className="flex items-center justify-center gap-2 py-0.5 text-[0.75rem] text-faint"
    >
      <span className="spinner" aria-hidden="true" />
      {text}
    </div>
  );
}

function ErrorBubble({ code, message }: { code: string; message: string }) {
  return (
    <div className="flex w-full justify-start">
      <div
        role="alert"
        className="max-w-[min(42rem,92%)] rounded-2xl border border-danger/35 bg-danger/5 px-4 py-3 text-sm"
      >
        <p className="flex items-center gap-2 font-semibold text-danger">
          <IconAlert size={15} />
          Agent gặp lỗi
        </p>
        <p className="mt-1 text-muted">{message}</p>
        <p className="mt-1.5 font-mono text-[0.68rem] uppercase tracking-wider text-faint">
          {code}
        </p>
      </div>
    </div>
  );
}

export function MessageThread({
  items,
  sessionId,
  loading,
  emptyState,
}: {
  items: ThreadItem[];
  sessionId: string;
  loading: boolean;
  emptyState: ReactNode;
}) {
  if (loading) {
    return (
      <div className="space-y-4 py-4" role="status" aria-label="Đang tải hội thoại">
        <Skeleton className="ml-auto h-16 w-2/3 rounded-2xl" />
        <Skeleton className="h-24 w-4/5 rounded-2xl" />
        <Skeleton className="h-28 w-full rounded-2xl" />
      </div>
    );
  }

  if (items.length === 0) return <>{emptyState}</>;

  return (
    <div className="space-y-3.5 py-4" aria-live="polite" aria-relevant="additions">
      {items.map((item) => {
        switch (item.kind) {
          case "message": {
            const meta = item.message.meta;
            const artifacts = artifactsOf(meta?.artifacts);
            const footnote =
              item.message.role === "assistant" ? modelFootnote(meta) : null;
            const tools = meta?.tool_calls?.length
              ? meta.tool_calls.map(toolItemFromPersisted)
              : null;
            return (
              <div key={item.id} className="space-y-3">
                <Bubble
                  role={item.message.role}
                  timestamp={item.message.created_at}
                  footnote={footnote ?? undefined}
                >
                  {item.message.role === "user" ? (
                    <p className="whitespace-pre-wrap break-words text-sm">{item.message.content}</p>
                  ) : (
                    <Markdown content={item.message.content} />
                  )}
                  {artifacts.length > 0 ? (
                    <ArtifactList
                      className="mt-3"
                      artifacts={artifacts}
                      sessionId={sessionId}
                      compact
                    />
                  ) : null}
                </Bubble>
                {tools
                  ? tools.map((tool) => (
                      <ToolCard key={tool.call_id} tool={tool} />
                    ))
                  : null}
              </div>
            );
          }
          case "tool":
            return <ToolCard key={item.id} tool={item.tool} />;
          case "status":
            return <StatusLine key={item.id} text={item.text} />;
          case "error":
            return <ErrorBubble key={item.id} code={item.code} message={item.message} />;
          case "stream":
            return (
              <Bubble key={item.id} role="assistant">
                <Markdown content={item.text} />
                <span className="ml-1 inline-block h-3.5 w-1.5 animate-pulse rounded-sm bg-accent align-middle" />
              </Bubble>
            );
        }
      })}
    </div>
  );
}
