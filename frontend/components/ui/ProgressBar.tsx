"use client";

import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export function ProgressBar({
  value,
  max,
  label,
  tone = "accent",
  className,
}: {
  /** 0–100 */
  value: number;
  max?: number;
  label: string;
  tone?: "accent" | "success" | "warning" | "danger";
  className?: string;
}) {
  const ratio = max && max > 0 ? (value / max) * 100 : value;
  const clamped = Math.min(100, Math.max(0, Number.isFinite(ratio) ? ratio : 0));
  const autoTone = clamped > 90 ? "danger" : clamped > 70 ? "warning" : tone;
  const barColor =
    autoTone === "danger"
      ? "bg-danger"
      : autoTone === "warning"
        ? "bg-warning"
        : autoTone === "success"
          ? "bg-success"
          : "bg-accent";

  return (
    <div
      className={cn("h-2 w-full overflow-hidden rounded-full bg-elevated", className)}
      role="progressbar"
      aria-label={label}
      aria-valuenow={Math.round(clamped)}
      aria-valuemin={0}
      aria-valuemax={100}
    >
      <div
        className={cn("h-full rounded-full transition-[width] duration-500", barColor)}
        style={{ width: `${clamped}%` }}
      />
    </div>
  );
}

export function MetricRow({
  icon,
  label,
  display,
  value,
  max,
  tone,
}: {
  icon?: ReactNode;
  label: string;
  display: string;
  value: number;
  max?: number;
  tone?: "accent" | "success" | "warning" | "danger";
}) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2 text-xs">
        <span className="flex items-center gap-1.5 text-muted">
          {icon}
          {label}
        </span>
        <span className="font-mono text-ink">{display}</span>
      </div>
      <ProgressBar value={value} max={max} label={label} tone={tone} />
    </div>
  );
}
