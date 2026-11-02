"use client";

import { useCallback, useEffect, useState } from "react";

import { IconClock } from "@/components/Icons";
import {
  DataTable,
  Panel,
  ReloadButton,
  ToolbarButton,
  type Column,
} from "@/components/admin/Primitives";
import { Badge, StateDot, type Tone } from "@/components/ui/Badge";
import { EmptyState, ErrorState } from "@/components/ui/EmptyState";
import { SkeletonList } from "@/components/ui/Skeleton";
import {
  closeAdminSession,
  listAdminSessions,
  type AdminSessionRow,
  type SessionStatus,
} from "@/lib/api";
import { describeError, formatCountdown, formatRelativeTime, sessionStatusLabel } from "@/lib/format";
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
    if (!window.confirm("Đóng phiên này ngay? Sandbox và toàn bộ file của phiên sẽ bị hủy.")) return;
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

  const remainingOf = (row: AdminSessionRow) =>
    Math.max(0, Math.round(row.remaining_seconds - Math.max(0, now - anchorAt) / 1000));

  const columns: Array<Column<AdminSessionRow>> = [
    {
      key: "title",
      label: "Đoạn chat",
      render: (row) => (
        <span className="block min-w-0">
          <span className="block truncate text-sm font-medium text-ink">
            {row.title || "Cuộc trò chuyện mới"}
          </span>
          <span className="block truncate text-[0.7rem] text-faint">
            {row.owner_email || "—"} · tạo {formatRelativeTime(row.created_at)}
          </span>
        </span>
      ),
    },
    {
      key: "runtime",
      label: "Môi trường",
      render: (row) => (
        <span className="inline-flex items-center gap-1.5 text-[0.72rem] text-muted">
          <StateDot state={row.has_sandbox ? "running" : "none"} />
          {row.has_sandbox ? "sandbox đang giữ" : "chưa có sandbox"}
        </span>
      ),
    },
    {
      key: "status",
      label: "Trạng thái",
      render: (row) => (
        <Badge tone={row.status === "ACTIVE" ? statusTone.ACTIVE : statusTone[row.status]}>
          {sessionStatusLabel(row.status)}
        </Badge>
      ),
    },
    {
      key: "left",
      label: "Còn lại",
      render: (row) => (
        <span className="font-mono text-[0.72rem] tabular-nums text-muted">
          {formatCountdown(remainingOf(row))}
        </span>
      ),
    },
    {
      key: "action",
      label: "",
      align: "end",
      render: (row) => (
        <ToolbarButton
          tone="danger"
          disabled={row.status !== "ACTIVE" && row.status !== "CLOSING"}
          busy={closing === row.id}
          onClick={() => void close(row.id)}
        >
          {closing === row.id ? "Đang đóng…" : "Đóng ngay"}
        </ToolbarButton>
      ),
    },
  ];

  return (
    <Panel
      title="Phiên làm việc"
      hint="Mọi phiên tự hủy sau 24 giờ; đây là danh sách còn hiệu lực theo bộ lọc."
      action={
        <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex items-center gap-2 text-xs text-muted">
            Trạng thái
            <select
              value={status}
              onChange={(event) => setStatus(event.target.value)}
              className="rounded-xl border border-line bg-panel px-2.5 py-1.5 text-xs text-ink focus:border-accent/60"
            >
              {FILTERS.map((filter) => (
                <option key={filter.value} value={filter.value}>
                  {filter.label}
                </option>
              ))}
            </select>
          </label>
          <ReloadButton onClick={() => void load()} busy={loading} />
        </div>
      }
    >
      {error ? <ErrorState message={error} onRetry={() => void load()} className="mb-3" /> : null}
      {loading ? (
        <SkeletonList rows={4} />
      ) : rows.length === 0 ? (
        <EmptyState
          icon={<IconClock size={18} />}
          title="Không có phiên nào"
          description="Chưa có phiên nào khớp bộ lọc hiện tại."
        />
      ) : (
        <DataTable
          columns={columns}
          rows={rows}
          getKey={(row) => row.id}
          template="minmax(0,2.4fr) minmax(0,1.1fr) minmax(0,0.9fr) 5.5rem 6.5rem"
        />
      )}
    </Panel>
  );
}
