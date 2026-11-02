"use client";

import { useCallback, useEffect, useState } from "react";

import { IconClock, IconRefresh } from "@/components/Icons";
import { SectionTitle } from "@/components/admin/Primitives";
import { Badge, StateDot, type Tone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { EmptyState, ErrorState } from "@/components/ui/EmptyState";
import { SkeletonList } from "@/components/ui/Skeleton";
import {
  closeAdminSession,
  listAdminSessions,
  type AdminSessionRow,
  type SessionStatus,
} from "@/lib/api";
import { describeError, formatCountdown, sandboxStateLabel, sessionStatusLabel } from "@/lib/format";
import { useNow } from "@/lib/hooks";

const FILTERS: Array<{ value: string; label: string }> = [
  { value: "", label: "Tất cả" },
  { value: "ACTIVE", label: "Đang hoạt động" },
  { value: "CLOSING", label: "Đang đóng" },
  { value: "EXPIRED", label: "Đã hết hạn" },
  { value: "DELETED", label: "Đã xóa" },
];

const statusTone: Record<SessionStatus, Tone> = {
  ACTIVE: "success",
  CLOSING: "warning",
  EXPIRED: "neutral",
  DELETED: "danger",
};

export function SessionsTab() {
  const [status, setStatus] = useState("");
  const [rows, setRows] = useState<AdminSessionRow[]>([]);
  const [anchorAt, setAnchorAt] = useState(() => Date.now());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [closing, setClosing] = useState<string | null>(null);
  const now = useNow(1000);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const list = await listAdminSessions(status ? (status as SessionStatus) : undefined);
      setRows(list);
      setAnchorAt(Date.now());
      setError(null);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [status]);

  useEffect(() => {
    void load();
  }, [load]);

  const close = async (id: string) => {
    if (!window.confirm("Đóng phiên này ngay? Sandbox và file của phiên sẽ bị hủy.")) return;
    setClosing(id);
    try {
      await closeAdminSession(id);
      setRows((previous) => previous.filter((row) => row.id !== id));
    } catch (err) {
      setError(describeError(err));
    } finally {
      setClosing(null);
    }
  };

  return (
    <section aria-label="Quản lý phiên" className="space-y-3">
      <SectionTitle
        action={
          <div className="flex flex-wrap items-center gap-2">
            <label className="inline-flex items-center gap-2 text-xs text-muted">
              Trạng thái
              <select
                value={status}
                onChange={(event) => setStatus(event.target.value)}
                className="rounded-xl border border-line bg-panel px-2.5 py-1.5 text-xs"
              >
                {FILTERS.map((filter) => (
                  <option key={filter.value} value={filter.value}>
                    {filter.label}
                  </option>
                ))}
              </select>
            </label>
            <Button variant="ghost" size="sm" onClick={() => void load()} aria-label="Tải lại danh sách phiên">
              <IconRefresh size={14} />
              Tải lại
            </Button>
          </div>
        }
      >
        Phiên làm việc
      </SectionTitle>

      {error ? <ErrorState message={error} onRetry={() => void load()} /> : null}

      {loading ? (
        <SkeletonList rows={4} />
      ) : rows.length === 0 ? (
        <EmptyState
          icon={<IconClock size={18} />}
          title="Không có phiên nào"
          description="Chưa có phiên nào khớp bộ lọc hiện tại."
        />
      ) : (
        <ul className="card space-y-1 p-1.5">
          {rows.map((row) => {
            const remaining = Math.max(
              0,
              Math.round(row.remaining_seconds - Math.max(0, now - anchorAt) / 1000),
            );
            const expired = remaining <= 0 || row.status !== "ACTIVE";
            return (
              <li
                key={row.id}
                className="flex flex-wrap items-center gap-2 rounded-xl px-3 py-2.5 hover:bg-elevated"
              >
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium">{row.title || "Cuộc trò chuyện mới"}</span>
                  <span className="block truncate text-[0.7rem] text-faint">
                    {row.user_email ?? "—"}
                    {typeof row.message_count === "number" ? ` · ${row.message_count} tin nhắn` : ""}
                  </span>
                </span>
                <span className="inline-flex items-center gap-1.5 text-[0.7rem] text-muted">
                  <StateDot state={row.sandbox_state ?? "none"} />
                  {sandboxStateLabel(row.sandbox_state)}
                </span>
                <Badge tone={expired ? "neutral" : statusTone[row.status]}>
                  {sessionStatusLabel(row.status)}
                </Badge>
                <span className="font-mono text-[0.7rem] tabular-nums text-muted">
                  {formatCountdown(remaining)}
                </span>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={row.status !== "ACTIVE" && row.status !== "CLOSING"}
                  loading={closing === row.id}
                  onClick={() => void close(row.id)}
                >
                  Đóng ngay
                </Button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
