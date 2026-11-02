"use client";

import { IconCpu, IconDrive, IconTerminal } from "@/components/Icons";
import { Badge, StateDot, type Tone } from "@/components/ui/Badge";
import { MetricRow } from "@/components/ui/ProgressBar";
import { SkeletonCard } from "@/components/ui/Skeleton";
import { formatKb, limitsToRows, sandboxStateLabel } from "@/lib/format";
import type { Limits, SandboxInfo, SandboxState } from "@/lib/api";

const stateTone: Record<SandboxState, Tone> = {
  none: "neutral",
  running: "success",
  stopped: "warning",
  destroyed: "danger",
};

function num(value: number | undefined): number {
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

export function SandboxStatus({
  sandbox,
  fallbackLimits,
  loading,
  error,
}: {
  sandbox: SandboxInfo | null;
  fallbackLimits?: Limits;
  loading: boolean;
  error: string | null;
}) {
  if (loading) return <SkeletonCard lines={4} />;

  const limits = (sandbox?.limits ?? fallbackLimits ?? {}) as Limits;
  const stats = sandbox?.stats ?? {};
  const memoryTotal = num(limits.memory_mb);
  const workspaceTotal = num(limits.workspace_mb);
  const cpuTotal = num(limits.cpu) * 100 || 100;

  return (
    <section aria-label="Trạng thái môi trường tạm thời" className="card space-y-3.5 p-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="panel-title flex items-center gap-1.5">
          <IconTerminal size={13} />
          Môi trường tạm thời
        </h2>
        <Badge tone={stateTone[sandbox?.state ?? "none"]} icon={<StateDot state={sandbox?.state ?? "none"} />}>
          {sandboxStateLabel(sandbox?.state)}
        </Badge>
      </div>

      {error ? (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      ) : null}

      <div className="space-y-2.5">
        <MetricRow
          icon={<IconCpu size={13} />}
          label="CPU"
          display={`${num(stats.cpu_pct).toFixed(1)}%`}
          value={num(stats.cpu_pct)}
          max={cpuTotal}
        />
        <MetricRow
          label="Bộ nhớ"
          display={
            memoryTotal > 0
              ? `${num(stats.mem_mb).toFixed(0)} / ${memoryTotal} MB`
              : `${num(stats.mem_mb).toFixed(0)} MB`
          }
          value={num(stats.mem_mb)}
          max={memoryTotal || undefined}
        />
        <MetricRow
          icon={<IconDrive size={13} />}
          label="Ổ đĩa làm việc"
          display={
            workspaceTotal > 0
              ? `${formatKb(stats.disk_kb)} / ${workspaceTotal} MB`
              : formatKb(stats.disk_kb)
          }
          value={num(stats.disk_kb)}
          max={workspaceTotal ? workspaceTotal * 1024 : undefined}
        />
      </div>

      {limitsToRows(limits).length > 0 ? (
        <div className="border-t border-line pt-3">
          <p className="panel-title mb-2">Giới hạn tài nguyên</p>
          <dl className="grid grid-cols-2 gap-x-3 gap-y-1.5 text-xs">
            {limitsToRows(limits).map((row) => (
              <div key={row.key} className="flex items-baseline justify-between gap-2">
                <dt className="truncate text-muted" title={row.label}>
                  {row.label}
                </dt>
                <dd className="shrink-0 font-mono text-ink">{row.value}</dd>
              </div>
            ))}
          </dl>
        </div>
      ) : null}
    </section>
  );
}
