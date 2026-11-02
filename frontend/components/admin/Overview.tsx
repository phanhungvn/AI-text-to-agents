"use client";

import { useCallback, useEffect, useState } from "react";

import {
  IconActivity,
  IconAlert,
  IconCpu,
  IconDrive,
  IconRefresh,
  IconSpark,
  IconUsers,
} from "@/components/Icons";
import { SectionTitle, StatCard, StatCardSkeleton } from "@/components/admin/Primitives";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ErrorState } from "@/components/ui/EmptyState";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { getAdminOverview, type AdminOverview } from "@/lib/api";
import {
  auditKindLabel,
  describeError,
  formatBytes,
  formatDateTime,
  formatRelativeTime,
  serviceStatusLabel,
} from "@/lib/format";

function pct(value: number | undefined): string {
  return typeof value === "number" && Number.isFinite(value) ? `${value.toFixed(1)}%` : "—";
}

export function OverviewTab() {
  const [data, setData] = useState<AdminOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const value = await getAdminOverview();
      setData(value);
      setError(null);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const id = window.setInterval(() => void load(), 30_000);
    return () => window.clearInterval(id);
  }, [load]);

  if (loading && !data) {
    return (
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 8 }, (_, index) => (
          <StatCardSkeleton key={index} />
        ))}
      </div>
    );
  }

  if (!data) return <ErrorState message={error ?? "Không tải được số liệu."} onRetry={() => void load()} />;

  const host = data.host ?? {};
  const errorRate = typeof data.error_rate === "number" ? data.error_rate : 0;
  const errorPct = errorRate <= 1 ? errorRate * 100 : errorRate;

  return (
    <div className="space-y-5">
      {error ? <ErrorState message={error} onRetry={() => void load()} /> : null}

      <div>
        <SectionTitle
          action={
            <Button variant="ghost" size="sm" onClick={() => void load()} aria-label="Tải lại số liệu">
              <IconRefresh size={14} />
              Tải lại
            </Button>
          }
        >
          Tổng quan nền tảng
        </SectionTitle>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard label="Người dùng" value={data.users_total} icon={<IconUsers size={15} />} />
          <StatCard label="Phiên hoạt động" value={data.sessions_active} tone="accent" />
          <StatCard label="Phiên đã hết hạn" value={data.sessions_expired} />
          <StatCard label="Sandbox đang chạy" value={data.sandboxes_running} tone="success" />
          <StatCard label="Tin nhắn hôm nay" value={data.messages_today} icon={<IconSpark size={15} />} />
          <StatCard
            label="Tỉ lệ lỗi"
            value={`${errorPct.toFixed(1)}%`}
            tone={errorPct > 10 ? "danger" : errorPct > 5 ? "warning" : "neutral"}
          />
          <StatCard label="Lượt gọi tool" value={data.tool_calls_total} icon={<IconActivity size={15} />} />
          <StatCard
            label="Lượt bị chính sách từ chối"
            value={data.denied_calls_total}
            tone={data.denied_calls_total > 0 ? "warning" : "neutral"}
            icon={<IconAlert size={15} />}
          />
        </div>
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <section aria-label="Tài nguyên máy chủ" className="card space-y-3 p-4">
          <SectionTitle>Tài nguyên máy chủ</SectionTitle>
          <div className="space-y-2.5">
            <div className="space-y-1">
              <div className="flex items-center justify-between text-xs">
                <span className="inline-flex items-center gap-1.5 text-muted">
                  <IconCpu size={13} /> CPU
                </span>
                <span className="font-mono">{pct(host.cpu_pct)}</span>
              </div>
              <ProgressBar value={host.cpu_pct ?? 0} label="CPU máy chủ" />
            </div>

            <div className="space-y-1">
              <div className="flex items-center justify-between text-xs">
                <span className="text-muted">Bộ nhớ</span>
                <span className="font-mono">
                  {formatBytes((host.mem_used_mb ?? 0) * 1024 * 1024)} /{" "}
                  {formatBytes((host.mem_total_mb ?? 0) * 1024 * 1024)}
                </span>
              </div>
              <ProgressBar
                value={host.mem_used_mb ?? 0}
                max={host.mem_total_mb || undefined}
                label="Bộ nhớ máy chủ"
              />
            </div>

            <div className="space-y-1">
              <div className="flex items-center justify-between text-xs">
                <span className="inline-flex items-center gap-1.5 text-muted">
                  <IconDrive size={13} /> Ổ đĩa
                </span>
                <span className="font-mono">
                  {host.disk_used_gb ?? 0} GB / {host.disk_total_gb ?? 0} GB
                </span>
              </div>
              <ProgressBar
                value={host.disk_used_gb ?? 0}
                max={host.disk_total_gb || undefined}
                label="Ổ đĩa máy chủ"
              />
            </div>
          </div>
        </section>

        <section aria-label="Trạng thái dịch vụ" className="card p-4">
          <SectionTitle>Dịch vụ</SectionTitle>
          {data.services?.length ? (
            <ul className="space-y-1.5">
              {data.services.map((service) => {
                const healthy = /ok|up|healthy|running/i.test(service.status);
                return (
                  <li
                    key={service.name}
                    className="flex items-center justify-between gap-3 rounded-xl border border-line bg-elevated px-3 py-2"
                  >
                    <span className="truncate font-mono text-[0.78rem]">{service.name}</span>
                    <Badge tone={healthy ? "success" : "danger"} title={service.status}>
                      {serviceStatusLabel(service.status)}
                    </Badge>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="text-xs text-muted">Không có thông tin dịch vụ.</p>
          )}
        </section>
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <section aria-label="Sự kiện an toàn" className="card p-4">
          <SectionTitle>Sự kiện an toàn</SectionTitle>
          {data.security_events?.length ? (
            <ul className="space-y-1.5">
              {data.security_events.slice(0, 12).map((event) => (
                <li key={event.id} className="rounded-xl border border-line bg-elevated px-3 py-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-[0.75rem] text-ink" title={event.kind}>
                      {auditKindLabel(event.kind)}
                    </span>
                    <span className="shrink-0 text-[0.65rem] text-faint">
                      {formatRelativeTime(event.created_at)}
                    </span>
                  </div>
                  <p className="mt-0.5 truncate text-[0.7rem] text-muted">
                    {event.user_email}
                    {event.detail ? ` · ${event.detail}` : ""}
                  </p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-xs text-muted">Chưa ghi nhận sự kiện an toàn nào.</p>
          )}
        </section>

        <section aria-label="Dọn dẹp tự động" className="card p-4">
          <SectionTitle>Chu kỳ dọn dẹp</SectionTitle>
          {data.cleanup_runs?.length ? (
            <ul className="space-y-1.5">
              {data.cleanup_runs.slice(0, 12).map((run) => (
                <li
                  key={run.id}
                  className="rounded-xl border border-line bg-elevated px-3 py-2 text-[0.72rem]"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-muted">{formatDateTime(run.created_at)}</span>
                    <span className="text-faint">{formatBytes(run.bytes_freed)}</span>
                  </div>
                  <p className="mt-0.5 text-ink">
                    {run.sessions_closed ?? 0} phiên đóng · {run.sandboxes_destroyed ?? 0} sandbox hủy
                  </p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-xs text-muted">Chưa có lần dọn dẹp nào được ghi nhận.</p>
          )}
        </section>
      </div>
    </div>
  );
}
