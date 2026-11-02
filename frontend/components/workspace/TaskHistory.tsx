"use client";

import { IconActivity } from "@/components/Icons";
import { Badge, type Tone } from "@/components/ui/Badge";
import { EmptyState } from "@/components/ui/EmptyState";
import { formatDuration, toolStatusLabel } from "@/lib/format";
import type { ToolItem } from "@/lib/workspace-types";

const toneFor: Record<ToolItem["status"], Tone> = {
  running: "info",
  ok: "success",
  error: "danger",
  denied: "warning",
};

/** Recent tool runs in this session (newest first). */
export function TaskHistory({ tasks }: { tasks: ToolItem[] }) {
  return (
    <section aria-label="Lịch sử thao tác" className="card space-y-3 p-4">
      <h2 className="panel-title flex items-center gap-1.5">
        <IconActivity size={13} />
        Lịch sử thao tác
      </h2>

      {tasks.length === 0 ? (
        <EmptyState
          className="px-3 py-6"
          title="Chưa có thao tác nào"
          description="Mỗi lệnh agent thực thi trong môi trường tạm thời sẽ được ghi lại ở đây."
        />
      ) : (
        <ul className="space-y-1.5" aria-live="polite">
          {tasks.map((task) => (
            <li
              key={task.call_id}
              className="flex items-center gap-2 rounded-xl border border-line bg-elevated px-2.5 py-2"
            >
              <span className="min-w-0 flex-1">
                <span className="block truncate font-mono text-[0.75rem] text-ink">{task.tool}</span>
                <span className="block text-[0.65rem] text-faint">
                  {typeof task.duration_ms === "number" ? formatDuration(task.duration_ms) : "—"}
                  {typeof task.exit_code === "number" ? ` · exit ${task.exit_code}` : ""}
                  {task.artifacts?.length ? ` · ${task.artifacts.length} file` : ""}
                </span>
              </span>
              <Badge tone={toneFor[task.status]}>{toolStatusLabel(task.status)}</Badge>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
