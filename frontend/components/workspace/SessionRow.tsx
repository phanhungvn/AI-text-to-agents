"use client";

import Link from "next/link";

import { IconClock, IconTrash } from "@/components/Icons";
import { Badge, StateDot, type Tone } from "@/components/ui/Badge";
import { formatCountdown, sessionStatusLabel } from "@/lib/format";
import type { SessionInfo } from "@/lib/api";
import { cn } from "@/lib/utils";

const statusTone: Record<SessionInfo["status"], Tone> = {
  ACTIVE: "success",
  CLOSING: "warning",
  EXPIRED: "neutral",
  DELETED: "danger",
};

export function SessionRow({
  session,
  now,
  anchorAt,
  active = false,
  onDelete,
}: {
  session: SessionInfo;
  /** Ticking timestamp from the parent list. */
  now: number;
  /** Timestamp when `remaining_seconds` was read from the API. */
  anchorAt: number;
  active?: boolean;
  onDelete?: (id: string) => void;
}) {
  const anchor = anchorAt;
  const remaining = Math.max(
    0,
    Math.round(session.remaining_seconds - Math.max(0, now - anchor) / 1000),
  );
  const expired = remaining <= 0 || session.status === "EXPIRED" || session.status === "DELETED";

  return (
    <li className="group relative">
      <Link
        href={`/chat/${session.id}`}
        aria-current={active ? "page" : undefined}
        className={cn(
          "flex flex-col gap-1.5 rounded-xl border px-3 py-2.5 transition-colors",
          active
            ? "border-accent/40 bg-accent-soft"
            : "border-transparent hover:border-line hover:bg-elevated",
        )}
      >
        <span className="flex items-center gap-2">
          <span className="min-w-0 flex-1 truncate text-sm font-medium text-ink">
            {session.title?.trim() || "Cuộc trò chuyện mới"}
          </span>
          <StateDot state={session.sandbox_state ?? "none"} />
        </span>

        <span className="flex items-center gap-2 text-[0.68rem]">
          <Badge tone={expired ? "neutral" : statusTone[session.status]} className="py-0">
            {expired ? "đã kết thúc" : sessionStatusLabel(session.status)}
          </Badge>
          <span
            className={cn(
              "ml-auto inline-flex items-center gap-1 font-mono tabular-nums",
              expired ? "text-faint" : remaining < 3600 ? "text-warning" : "text-muted",
            )}
            title="Thời gian còn lại của phiên"
          >
            <IconClock size={11} />
            {expired ? "00:00:00" : formatCountdown(remaining)}
          </span>
        </span>
      </Link>

      {onDelete ? (
        <button
          type="button"
          onClick={() => onDelete(session.id)}
          aria-label={`Xóa phiên ${session.title || ""}`}
          title="Xóa phiên"
          className={cn(
            "absolute right-1.5 top-1.5 rounded-lg p-1 text-faint opacity-0 transition-opacity hover:bg-danger/10 hover:text-danger focus-visible:opacity-100",
            "group-hover:opacity-100",
          )}
        >
          <IconTrash size={13} />
        </button>
      ) : null}
    </li>
  );
}
