"use client";

import type { ReactNode } from "react";

import { Skeleton } from "@/components/ui/Skeleton";
import { cn } from "@/lib/utils";

export function StatCard({
  label,
  value,
  hint,
  tone = "neutral",
  icon,
}: {
  label: string;
  value: ReactNode;
  hint?: string;
  tone?: "neutral" | "success" | "warning" | "danger" | "accent";
  icon?: ReactNode;
}) {
  const valueColor =
    tone === "danger"
      ? "text-danger"
      : tone === "warning"
        ? "text-warning"
        : tone === "success"
          ? "text-success"
          : tone === "accent"
            ? "text-accent"
            : "text-ink";
  return (
    <div className="card space-y-1.5 p-4">
      <div className="flex items-center justify-between gap-2">
        <p className="panel-title truncate">{label}</p>
        {icon ? <span className="shrink-0 text-faint">{icon}</span> : null}
      </div>
      <p className={cn("font-mono text-xl font-semibold tabular-nums", valueColor)}>{value}</p>
      {hint ? <p className="text-[0.7rem] text-faint">{hint}</p> : null}
    </div>
  );
}

export function StatCardSkeleton() {
  return (
    <div className="card space-y-2 p-4">
      <Skeleton className="h-3 w-24" />
      <Skeleton className="h-6 w-16" />
    </div>
  );
}

export function TabButton({
  active,
  onClick,
  children,
  icon,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={active ? "true" : undefined}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-sm transition-colors",
        active ? "bg-accent-soft text-accent-ink" : "text-muted hover:bg-elevated hover:text-ink",
      )}
    >
      {icon}
      {children}
    </button>
  );
}

export function SectionTitle({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
      <h2 className="panel-title">{children}</h2>
      {action}
    </div>
  );
}
