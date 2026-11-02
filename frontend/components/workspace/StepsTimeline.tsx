"use client";

import { IconActivity, IconChevron } from "@/components/Icons";
import { useState } from "react";
import { cn } from "@/lib/utils";
import { toolStatusLabel } from "@/lib/format";
import type { StepEntry } from "@/lib/workspace-types";

const dotColor: Record<StepEntry["status"], string> = {
  running: "bg-info",
  ok: "bg-success",
  error: "bg-danger",
  denied: "bg-warning",
};

/** Compact "agent steps" timeline shown above the thread while/after a run. */
export function StepsTimeline({ steps }: { steps: StepEntry[] }) {
  const [open, setOpen] = useState(true);
  if (steps.length === 0) return null;

  return (
    <section
      aria-label="Các bước của agent"
      className="card px-3.5 py-3 text-xs"
    >
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="flex w-full items-center gap-2 text-left"
      >
        <IconActivity size={14} className="text-accent" />
        <span className="panel-title">Các bước của agent</span>
        <span className="ml-auto flex items-center gap-1.5 text-faint">
          {steps.length} bước
          <IconChevron size={13} direction={open ? "down" : "right"} />
        </span>
      </button>

      {open ? (
        <ol className="mt-2.5 space-y-1.5">
          {steps.map((step) => (
            <li key={step.call_id} className="flex items-center gap-2.5">
              <span
                className={cn(
                  "grid h-5 w-5 shrink-0 place-items-center rounded-full bg-elevated font-mono text-[0.65rem] text-muted",
                )}
              >
                {step.step}
              </span>
              <span className={cn("h-1.5 w-1.5 shrink-0 rounded-full", dotColor[step.status])} />
              <span className="truncate font-mono text-[0.75rem] text-ink">{step.tool}</span>
              <span className="ml-auto shrink-0 text-[0.68rem] text-faint">
                {toolStatusLabel(step.status)}
              </span>
            </li>
          ))}
        </ol>
      ) : null}
    </section>
  );
}
