"use client";

import { useEffect, useState } from "react";

import { BarList, CHART_COLORS, Gauge, Sparkline, StackedBars, TrendChart } from "@/components/admin/Charts";
import {
  InlineMessage,
  Panel,
  ReloadButton,
  StatCard,
  StatCardSkeleton,
  ToolbarButton,
  useAsync,
} from "@/components/admin/Primitives";
import type { TabKey } from "@/components/admin/tabs";
import {
  IconAlert,
  IconActivity,
  IconClock,
  IconCpu,
  IconDrive,
  IconLayers,
  IconSettings,
  IconShield,
  IconSpark,
  IconTag,
  IconTerminal,
  IconUsers,
} from "@/components/Icons";
import { Badge, StateDot } from "@/components/ui/Badge";
import { ErrorState } from "@/components/ui/EmptyState";
import {
  getAdminMetrics,
  getAdminOverview,
  getAdminStats,
  type AdminMetrics,
  type AdminStats,
} from "@/lib/api";
import {
  auditDetailText,
  auditKindLabel,
  dayLabel,
  formatBytes,
  formatCompact,
  formatNumber,
  formatRelativeTime,
  serviceStatusLabel,
} from "@/lib/format";
import { cn } from "@/lib/utils";

const DAY_OPTIONS = [7, 14, 30];

function rate(errorRate: number | undefined): number {
  const value = typeof errorRate === "number" ? errorRate : 0;
  return value <= 1 ? value * 100 : value;
}

function ServiceRow({ name, status }: { name: string; status: string }) {
  const healthy = /ok|up|healthy|running/i.test(status);
  return (
    <li className="flex items-center justify-between gap-3 rounded-xl border border-line bg-elevated px-3 py-2">
      <span className="flex items-center gap-2 truncate font-mono text-[0.78rem] text-ink">
        <StateDot state={healthy ? "running" : "stopped"} />
        {name}
      </span>
      <Badge tone={healthy ? "success" : "danger"} title={status}>
        {serviceStatusLabel(status)}
      </Badge>
    </li>
  );
}

function GaugeStrip({ metrics }: { metrics: AdminMetrics | null }) {
  const cpu = metrics?.cpu?.percent ?? 0;
  const memory = metrics?.memory;
  const disk = metrics?.disk;
  const diskPercent =
    disk && disk.total_gb ? (disk.used_gb / disk.total_gb) * 100 : 0;
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
      <Gauge
        label="CPU"
        percent={cpu}
        display={
          metrics?.cpu ? `${cpu.toFixed(1)}% · ${metrics.cpu.cores} lõi · ${metrics.cpu.load_1m}` : "—"
        }
      />
      <Gauge
        label="RAM"
        percent={memory?.percent ?? 0}
        display={
          memory
            ? `${formatBytes(memory.used_mb * 1024 * 1024)} / ${formatBytes(memory.total_mb * 1024 * 1024)}`
            : "—"
        }
      />
      <Gauge
        label="Ổ đĩa"
        percent={diskPercent}
        display={disk ? `${formatNumber(disk.used_gb)} / ${formatNumber(disk.total_gb)} GB` : "—"}
      />
    </div>
  );
}

export function HomeTab({ onNavigate }: { onNavigate: (tab: TabKey) => void }) {
  const [days, setDays] = useState(14);
  const overview = useAsync(getAdminOverview);
  const metrics = useAsync(getAdminMetrics);
  const stats = useAsync(() => getAdminStats(days), [days]);

  useEffect(() => {
    const overviewId = window.setInterval(() => void overview.reload(), 30_000);
    const metricsId = window.setInterval(() => void metrics.reload(), 15_000);
    return () => {
      window.clearInterval(overviewId);
      window.clearInterval(metricsId);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const data = overview.data;
  const series = stats.data?.series ?? [];
  const labels = series.map((row) => dayLabel(row.day));

  if (overview.loading && !data) {
    return (
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 8 }, (_, index) => (
          <StatCardSkeleton key={index} />
        ))}
      </div>
    );
  }
  if (!data) return <ErrorState message={overview.error ?? "Không tải được số liệu."} onRetry={() => void overview.reload()} />;

  const errorPct = rate(data.error_rate);
  const host = data.host ?? {};
  const runtimeOk = data.sandbox?.runtime_available ?? false;

  return (
    <div className="space-y-4">
      {runtimeOk ? null : (
        <InlineMessage kind="error">
          Runtime cách ly ({data.sandbox?.runtime ?? "gVisor"}) không khả dụng. Chạy mã trong phiên đã bị
          khoá để không thực thi trên host — hãy bật lại runtime rồi mở khoá tính năng.
        </InlineMessage>
      )}
      {metrics.data && metrics.data.ok === false ? (
        <InlineMessage kind="error">
          Không đọc được tài nguyên máy chủ: {metrics.data.error ?? "Sandbox Manager không phản hồi."}
        </InlineMessage>
      ) : null}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          label="Người dùng"
          value={formatNumber(data.users_total)}
          icon={<IconUsers size={15} />}
          hint={<button type="button" className="text-accent hover:underline" onClick={() => onNavigate("users")}>Quản lý người dùng</button>}
        />
        <StatCard
          label="Đoạn chat đang mở"
          value={formatNumber(data.sessions_active)}
          tone="accent"
          icon={<IconClock size={15} />}
          hint={`${formatNumber(data.sessions_expired)} phiên đã kết thúc`}
        />
        <StatCard
          label="Tin nhắn hôm nay"
          value={formatNumber(data.messages_today)}
          icon={<IconSpark size={15} />}
          hint={<Sparkline values={series.slice(-14).map((row) => row.messages)} />}
        />
        <StatCard
          label="Token hôm nay"
          value={formatCompact(data.tokens_today ?? 0)}
          hint={<Sparkline values={series.slice(-14).map((row) => row.tokens)} color={CHART_COLORS.INFO} />}
        />
        <StatCard
          label="Sandbox đang chạy"
          value={`${formatNumber(data.sandboxes_running)} / ${formatNumber(data.sandbox?.cap ?? 0)}`}
          tone={data.sandboxes_running >= (data.sandbox?.cap ?? 0) ? "warning" : "success"}
          icon={<IconCpu size={15} />}
          hint={`Runtime: ${data.sandbox?.runtime ?? "—"}`}
        />
        <StatCard
          label="Tỉ lệ lỗi tool"
          value={`${errorPct.toFixed(1)}%`}
          tone={errorPct > 10 ? "danger" : errorPct > 5 ? "warning" : "neutral"}
          icon={<IconAlert size={15} />}
          hint={`${formatNumber(data.tool_calls_total)} lượt gọi tool`}
        />
        <StatCard
          label="Bị chính sách từ chối"
          value={formatNumber(data.denied_calls_total)}
          tone={data.denied_calls_total > 0 ? "warning" : "neutral"}
          icon={<IconShield size={15} />}
          hint="Mọi lời gọi đều qua Policy Engine trước khi chạy"
        />
        <StatCard
          label="Gói / Model đang bật"
          value={`${formatNumber(data.plans_active ?? 0)} · ${formatNumber(data.models_active ?? 0)}`}
          hint={
            <span className="flex gap-2">
              <button type="button" className="text-accent hover:underline" onClick={() => onNavigate("plans")}>
                Gói
              </button>
              <button type="button" className="text-accent hover:underline" onClick={() => onNavigate("models")}>
                Model
              </button>
            </span>
          }
        />
      </div>

      <Panel
        title={`Lưu lượng ${days} ngày`}
        hint="Đếm từ bảng của nền tảng; ngày không có hoạt động vẫn nằm trên trục."
        action={
          <div className="flex items-center gap-1.5">
            {DAY_OPTIONS.map((option) => (
              <button
                key={option}
                type="button"
                onClick={() => setDays(option)}
                aria-pressed={days === option}
                className={cn(
                  "rounded-lg px-2.5 py-1 text-xs transition-colors",
                  days === option ? "bg-accent-soft text-accent-ink" : "text-muted hover:bg-elevated",
                )}
              >
                {option} ngày
              </button>
            ))}
            <ReloadButton onClick={() => void stats.reload()} busy={stats.loading} />
          </div>
        }
      >
        {stats.error ? (
          <InlineMessage kind="error">{stats.error}</InlineMessage>
        ) : series.length === 0 ? (
          <p className="text-xs text-muted">Đang tải số liệu…</p>
        ) : (
          <div className="space-y-6">
            <TrendChart
              labels={labels}
              formatValue={(value) => formatCompact(Math.round(value))}
              series={[
                { name: "Tin nhắn", color: CHART_COLORS.ACCENT, values: series.map((row) => row.messages) },
                {
                  name: "Đoạn chat tạo mới",
                  color: CHART_COLORS.SUCCESS,
                  values: series.map((row) => row.sessions),
                  area: false,
                },
                {
                  name: "Lượt gọi tool",
                  color: CHART_COLORS.WARNING,
                  values: series.map((row) => row.tool_calls),
                  area: false,
                },
              ]}
            />
            <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <StackedBars
                labels={labels}
                height={170}
                formatValue={(value) => formatCompact(Math.round(value))}
                segments={[
                  {
                    name: "Tool chạy được",
                    color: CHART_COLORS.ACCENT,
                    values: series.map((row) => Math.max(0, row.tool_calls - row.denials - row.errors)),
                  },
                  { name: "Chính sách từ chối", color: CHART_COLORS.DANGER, values: series.map((row) => row.denials) },
                  { name: "Lỗi khi chạy", color: CHART_COLORS.WARNING, values: series.map((row) => row.errors) },
                ]}
              />
              <TrendChart
                labels={labels}
                height={170}
                formatValue={(value) => formatCompact(Math.round(value))}
                series={[
                  { name: "Token tiêu thụ", color: CHART_COLORS.INFO, values: series.map((row) => row.tokens) },
                ]}
              />
            </div>
          </div>
        )}
      </Panel>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Panel title="Tool được dùng nhiều" hint="Số lượt gọi và số lượt bị từ chối.">
          <BarList
            items={(stats.data?.top_tools ?? []).map((row) => ({
              label: row.tool,
              value: row.calls,
              note: row.denied ? `${row.denied} bị chặn` : undefined,
            }))}
            emptyLabel="Chưa có lượt gọi tool nào."
          />
        </Panel>
        <Panel title="Tiêu thụ token nhiều nhất" hint={`Trong ${days} ngày gần nhất.`}>
          <BarList
            color={CHART_COLORS.INFO}
            items={(stats.data?.top_users ?? []).map((row) => ({
              label: row.email || row.user_id,
              value: row.tokens,
            }))}
            format={(value) => formatCompact(value)}
            emptyLabel="Chưa ghi nhận lượt dùng AI nào."
          />
        </Panel>
        <Panel
          title="Dịch vụ"
          action={
            <ToolbarButton onClick={() => onNavigate("logs")}>
              <IconTerminal size={13} />
              Nhật ký
            </ToolbarButton>
          }
        >
          <ul className="space-y-1.5">
            {(data.services ?? []).map((service) => (
              <ServiceRow key={service.name} name={service.name} status={service.status} />
            ))}
          </ul>
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            <button
              type="button"
              onClick={() => onNavigate("chat")}
              className="flex items-center gap-2 rounded-xl border border-line bg-elevated px-3 py-2 text-xs text-muted hover:border-accent/40 hover:text-ink"
            >
              <IconSettings size={14} /> Giới hạn chat
            </button>
            <button
              type="button"
              onClick={() => onNavigate("ai")}
              className="flex items-center gap-2 rounded-xl border border-line bg-elevated px-3 py-2 text-xs text-muted hover:border-accent/40 hover:text-ink"
            >
              <IconLayers size={14} /> Cấu hình AI
            </button>
          </div>
        </Panel>
      </div>

      <Panel
        title="Tài nguyên máy chủ"
        hint="Đọc từ Sandbox Manager — backend không có shell trên host."
        action={
          <ToolbarButton onClick={() => void metrics.reload()} disabled={metrics.loading}>
            <IconActivity size={13} />
            Cập nhật
          </ToolbarButton>
        }
      >
        <GaugeStrip metrics={metrics.data ?? null} />
        <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[0.7rem] text-faint">
          <span>RAM trống: {formatBytes((host.mem_available_mb ?? 0) * 1024 * 1024)}</span>
          <span>Ổ đĩa trống: {formatNumber(host.disk_free_gb ?? 0)} GB</span>
          <span>
            Sandbox: {formatNumber(metrics.data?.sandboxes?.running ?? data.sandboxes_running)} đang chạy /{" "}
            {formatNumber(metrics.data?.sandboxes?.cap ?? data.sandbox?.cap ?? 0)} tối đa
          </span>
        </p>
      </Panel>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Panel
          title="Sự kiện an toàn"
          action={
            <ToolbarButton onClick={() => onNavigate("audit")}>
              <IconShield size={13} /> Xem kiểm toán
            </ToolbarButton>
          }
        >
          {data.security_events?.length ? (
            <ul className="space-y-1.5">
              {data.security_events.slice(0, 10).map((event) => {
                const detail = auditDetailText(event.detail);
                return (
                <li key={event.id} className="rounded-xl border border-line bg-elevated px-3 py-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="min-w-0 truncate text-[0.78rem] text-ink" title={event.kind}>
                      {auditKindLabel(event.kind)}
                    </span>
                    <span className="shrink-0 text-[0.65rem] text-faint">
                      {formatRelativeTime(event.created_at)}
                    </span>
                  </div>
                  {detail ? (
                    <p className="mt-0.5 truncate text-[0.7rem] text-muted">{detail}</p>
                  ) : null}
                </li>
                );
              })}
            </ul>
          ) : (
            <p className="text-xs text-muted">Chưa ghi nhận sự kiện an toàn nào.</p>
          )}
        </Panel>

        <Panel
          title="Chu kỳ dọn dẹp"
          hint="Worker quét TTL mỗi 30 giây và tiếp tục dọn dẹp sau khi khởi động lại."
          action={
            <ToolbarButton onClick={() => onNavigate("plans")}>
              <IconTag size={13} /> Gói sử dụng
            </ToolbarButton>
          }
        >
          {data.cleanup_runs?.length ? (
            <ul className="space-y-1.5">
              {data.cleanup_runs.slice(0, 10).map((run) => (
                <li key={run.id} className="rounded-xl border border-line bg-elevated px-3 py-2 text-[0.72rem]">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-muted">{formatRelativeTime(run.created_at)}</span>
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
        </Panel>
      </div>
    </div>
  );
}
