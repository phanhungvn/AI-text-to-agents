"use client";

import { IconClock } from "@/components/Icons";
import { Button } from "@/components/ui/Button";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { Skeleton } from "@/components/ui/Skeleton";
import { formatCountdown } from "@/lib/format";
import { cn } from "@/lib/utils";

/** Prominent live countdown of the session's remaining lifetime. */
export function SessionCountdown({
  remaining,
  total,
  loading,
  expired,
  onNewSession,
}: {
  remaining: number;
  total?: number;
  loading: boolean;
  expired: boolean;
  onNewSession: () => void;
}) {
  if (loading) return <Skeleton className="h-24 w-full rounded-2xl" />;

  const urgent = !expired && remaining > 0 && remaining < 3600;

  return (
    <section
      aria-label="Thời gian còn lại của phiên"
      className={cn(
        "card space-y-2.5 p-4",
        expired ? "border-danger/40" : urgent ? "border-warning/50" : "border-line",
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="panel-title flex items-center gap-1.5">
          <IconClock size={13} />
          Thời gian còn lại
        </h2>
        <span
          className={cn(
            "rounded-full border px-2 py-0.5 text-[0.65rem] font-medium",
            expired
              ? "border-danger/30 bg-danger/10 text-danger"
              : urgent
                ? "border-warning/30 bg-warning/10 text-warning"
                : "border-line bg-elevated text-muted",
          )}
        >
          {expired ? "đã kết thúc" : urgent ? "sắp hết hạn" : "đang hoạt động"}
        </span>
      </div>

      <p
        aria-live="off"
        className={cn(
          "font-mono text-2xl font-semibold tracking-tight tabular-nums",
          expired ? "text-danger" : urgent ? "text-warning" : "text-ink",
        )}
      >
        {expired ? "00:00:00" : formatCountdown(remaining)}
      </p>

      {total && total > 0 ? (
        <ProgressBar
          value={remaining}
          max={total}
          label="Tỷ lệ thời gian còn lại"
          tone={expired ? "danger" : "accent"}
        />
      ) : null}

      {expired ? (
        <Button className="mt-1 w-full" onClick={onNewSession}>
          Tạo phiên mới
        </Button>
      ) : null}
    </section>
  );
}
