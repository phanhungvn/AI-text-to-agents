"use client";

import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export type Tone = "neutral" | "accent" | "success" | "warning" | "danger" | "info";

const tones: Record<Tone, string> = {
  neutral: "bg-elevated text-muted border-line",
  accent: "bg-accent-soft text-accent-ink border-accent/30",
  success: "bg-success/10 text-success border-success/30",
  warning: "bg-warning/10 text-warning border-warning/30",
  danger: "bg-danger/10 text-danger border-danger/30",
  info: "bg-info/10 text-info border-info/30",
};

export function Badge({
  tone = "neutral",
  className,
  children,
  icon,
  title,
}: {
  tone?: Tone;
  className?: string;
  children: ReactNode;
  icon?: ReactNode;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[0.7rem] font-medium leading-5",
        tones[tone],
        className,
      )}
    >
      {icon}
      {children}
    </span>
  );
}

/** Status dot used for sandbox state in the session list. */
export function StateDot({
  state,
  className,
}: {
  state: "none" | "running" | "stopped" | "destroyed";
  className?: string;
}) {
  const color =
    state === "running"
      ? "bg-success"
      : state === "stopped"
        ? "bg-warning"
        : state === "destroyed"
          ? "bg-danger"
          : "bg-faint";
  return (
    <span
      className={cn("relative inline-flex h-2 w-2 shrink-0", className)}
      title={state}
    >
      <span className={cn("absolute inset-0 rounded-full", color)} />
      {state === "running" ? (
        <span className="absolute -inset-1 animate-ping rounded-full bg-success/40" />
      ) : null}
    </span>
  );
}
