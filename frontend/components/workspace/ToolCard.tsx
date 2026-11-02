"use client";

import { useId, useState, type ReactElement } from "react";

import { IconAlert, IconChevron, IconCheck, IconClose, IconTerminal } from "@/components/Icons";
import { ArtifactList } from "@/components/workspace/ArtifactList";
import { Badge, type Tone } from "@/components/ui/Badge";
import { formatDuration, prettyJson, toolStatusLabel, truncate } from "@/lib/format";
import type { ToolItem, ToolItemStatus } from "@/lib/workspace-types";
import { cn } from "@/lib/utils";

const statusTone: Record<ToolItemStatus, Tone> = {
  running: "info",
  ok: "success",
  error: "danger",
  denied: "warning",
};

const statusIcon: Record<ToolItemStatus, ReactElement> = {
  running: <IconTerminal size={13} />,
  ok: <IconCheck size={13} />,
  error: <IconAlert size={13} />,
  denied: <IconClose size={13} />,
};

function OutputPane({ label, text, tone }: { label: string; text: string; tone: "stdout" | "stderr" }) {
  return (
    <div className="min-w-0">
      <p className={cn("mb-1 font-mono text-[0.68rem] uppercase tracking-wider", tone === "stderr" ? "text-danger" : "text-faint")}>
        {label}
      </p>
      <pre
        className={cn(
          "scroll-slim max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-lg border bg-code px-3 py-2 font-mono text-[0.78rem] leading-relaxed",
          tone === "stderr" ? "border-danger/25 text-danger/90" : "border-line text-ink",
        )}
      >
        {text}
      </pre>
    </div>
  );
}

export function ToolCard({ tool, sessionId }: { tool: ToolItem; sessionId: string }) {
  const [showArgs, setShowArgs] = useState(false);
  const argsId = useId();
  const denied = tool.status === "denied";

  const hasOutput = Boolean(tool.stdout && tool.stdout.trim().length > 0);
  const hasErrorOutput = Boolean(tool.stderr && tool.stderr.trim().length > 0);

  return (
    <article
      className={cn(
        "card animate-fade-in overflow-hidden text-sm",
        denied && "border-warning/40",
        tool.status === "error" && "border-danger/30",
      )}
      aria-live="polite"
    >
      <header className="flex flex-wrap items-center gap-2 border-b border-line px-3.5 py-2.5">
        <span className="grid h-7 w-7 place-items-center rounded-lg bg-accent-soft text-accent">
          <IconTerminal size={15} />
        </span>
        <span className="font-mono text-[0.8125rem] font-semibold text-ink">{tool.tool}</span>
        {tool.step ? (
          <span className="text-[0.7rem] text-faint">bước {tool.step}</span>
        ) : null}
        <span className="ml-auto flex items-center gap-2">
          {typeof tool.duration_ms === "number" ? (
            <span className="font-mono text-[0.7rem] text-faint">
              {formatDuration(tool.duration_ms)}
            </span>
          ) : null}
          {typeof tool.exit_code === "number" ? (
            <span
              className={cn(
                "rounded-md border px-1.5 py-0.5 font-mono text-[0.68rem]",
                tool.exit_code === 0
                  ? "border-line bg-elevated text-muted"
                  : "border-danger/30 bg-danger/5 text-danger",
              )}
              title="Mã thoát (exit code)"
            >
              exit {tool.exit_code}
            </span>
          ) : null}
          <Badge tone={statusTone[tool.status]} icon={statusIcon[tool.status]}>
            {toolStatusLabel(tool.status)}
          </Badge>
        </span>
      </header>

      <div className="space-y-3 px-3.5 py-3">
        {tool.arguments ? (
          <div>
            <button
              type="button"
              onClick={() => setShowArgs((value) => !value)}
              aria-expanded={showArgs}
              aria-controls={argsId}
              className="inline-flex items-center gap-1.5 rounded-lg px-1.5 py-1 text-xs font-medium text-muted hover:bg-elevated hover:text-ink"
            >
              <IconChevron size={13} direction={showArgs ? "down" : "right"} />
              Tham số
              {!showArgs ? (
                <span className="font-mono text-[0.7rem] text-faint">
                  {truncate(JSON.stringify(tool.arguments), 72)}
                </span>
              ) : null}
            </button>
            {showArgs ? (
              <pre
                id={argsId}
                className="scroll-slim mt-2 max-h-56 overflow-auto rounded-lg border border-line bg-code px-3 py-2 font-mono text-[0.75rem] leading-relaxed text-ink"
              >
                {prettyJson(tool.arguments)}
              </pre>
            ) : null}
          </div>
        ) : null}

        {hasOutput || hasErrorOutput ? (
          <div className="grid gap-2.5 md:grid-cols-2">
            {hasOutput ? <OutputPane label="stdout" text={tool.stdout ?? ""} tone="stdout" /> : null}
            {hasErrorOutput ? (
              <OutputPane label="stderr" text={tool.stderr ?? ""} tone="stderr" />
            ) : null}
          </div>
        ) : tool.status === "running" ? (
          <p className="flex items-center gap-2 font-mono text-xs text-faint">
            <span className="spinner" aria-hidden="true" />
            Đang chờ kết quả từ môi trường tạm thời…
          </p>
        ) : null}

        {denied || tool.policy?.decision === "deny" ? (
          <div className="rounded-xl border border-warning/35 bg-warning/5 px-3 py-2">
            <p className="text-xs font-semibold text-warning">Chính sách an toàn: từ chối</p>
            {tool.policy?.reason ? (
              <p className="mt-1 text-xs text-muted">{tool.policy.reason}</p>
            ) : null}
          </div>
        ) : tool.policy?.reason && tool.status !== "running" ? (
          <p className="text-[0.7rem] text-faint">
            Chính sách: {tool.policy.decision === "allow" ? "cho phép" : "từ chối"} —{" "}
            {tool.policy.reason}
          </p>
        ) : null}

        {tool.artifacts && tool.artifacts.length > 0 ? (
          <ArtifactList artifacts={tool.artifacts} sessionId={sessionId} />
        ) : null}
      </div>
    </article>
  );
}
