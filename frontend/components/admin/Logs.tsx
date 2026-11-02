"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Gauge } from "@/components/admin/Charts";
import {
  InlineMessage,
  Panel,
  SelectField,
  SwitchField,
  ToolbarButton,
  useAsync,
  type Option,
} from "@/components/admin/Primitives";
import { IconActivity, IconDownload, IconTrash } from "@/components/Icons";
import { Badge } from "@/components/ui/Badge";
import {
  adminLogStreamUrl,
  getAdminLogs,
  getAdminMetrics,
  LOG_LEVELS,
  type AdminMetrics,
  type LogLine,
} from "@/lib/api";
import { describeError, formatBytes, formatNumber, serviceStatusLabel } from "@/lib/format";
import { cn } from "@/lib/utils";

/** Bộ nhớ đệm trong trình duyệt: giữ 400 dòng gần nhất, dòng cũ nhất bị bỏ. */
const MAX_LINES = 400;
const HISTORY_LIMIT = 500;
const METRICS_EVERY_MS = 10_000;

const LEVEL_OPTIONS: Option[] = [
  { value: "", label: "Tất cả cấp độ" },
  ...LOG_LEVELS.map((level) => ({ value: level, label: level })),
];

const LEVEL_COLOR: Record<string, string> = {
  DEBUG: "text-faint",
  INFO: "text-muted",
  WARNING: "text-warning",
  ERROR: "text-danger",
};

type Connection = "connecting" | "live" | "lost";

type Frame =
  | { kind: "line"; line: LogLine }
  | { kind: "error"; message: string }
  | { kind: "skip" };

/** Dữ liệu của SSE: chỉ nhận dòng log, bỏ qua khung comment và mọi khung lạ. */
function readFrame(raw: string): Frame {
  if (typeof raw !== "string" || raw.startsWith(":")) return { kind: "skip" };
  let payload: unknown;
  try {
    payload = JSON.parse(raw);
  } catch {
    return { kind: "skip" };
  }
  if (typeof payload !== "object" || payload === null) return { kind: "skip" };
  const item = payload as Record<string, unknown>;

  if (item.type === "error") {
    return { kind: "error", message: typeof item.message === "string" ? item.message : "Máy chủ không gửi được log." };
  }
  if (item.type !== "line") return { kind: "skip" };
  if (typeof item.t !== "string" || typeof item.msg !== "string") return { kind: "skip" };

  return {
    kind: "line",
    line: {
      t: item.t,
      lv: typeof item.lv === "string" ? item.lv : "INFO",
      proc: typeof item.proc === "string" ? item.proc : "",
      src: typeof item.src === "string" ? item.src : "",
      msg: item.msg,
    },
  };
}

function clockOf(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "--:--:--";
  return date.toLocaleTimeString("vi-VN", { hour12: false });
}

function keepLatest(lines: LogLine[]): LogLine[] {
  return lines.length > MAX_LINES ? lines.slice(lines.length - MAX_LINES) : lines;
}

function procLabel(proc: string): string {
  return proc || "backend";
}

function GaugeStrip({ metrics }: { metrics: AdminMetrics | null }) {
  const cpu = metrics?.cpu?.percent ?? 0;
  const memory = metrics?.memory;
  const disk = metrics?.disk;
  const diskPercent = disk && disk.total_gb ? (disk.used_gb / disk.total_gb) * 100 : 0;

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
      <Gauge
        label="CPU"
        percent={cpu}
        display={
          metrics?.cpu
            ? `${cpu.toFixed(1)}% · ${metrics.cpu.cores} lõi · tải ${metrics.cpu.load_1m}`
            : "—"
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

export function LogsTab() {
  const [level, setLevel] = useState("");
  const [lines, setLines] = useState<LogLine[]>([]);
  const [connection, setConnection] = useState<Connection>("connecting");
  const [streamNote, setStreamNote] = useState<string | null>(null);
  const [autoScroll, setAutoScroll] = useState(true);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  /** Tăng lên mỗi lần retry để effect mở lại dòng sự kiện với backoff đã đặt lịch. */
  const [reconnect, setReconnect] = useState(0);

  const metrics = useAsync(getAdminMetrics);
  const boxRef = useRef<HTMLDivElement | null>(null);
  const pinnedRef = useRef(true);

  const append = useCallback((line: LogLine) => {
    setLines((previous) => {
      const last = previous[previous.length - 1];
      // A reconnect replays the tail of the stream; the same line twice in a row is the
      // replay, not a second event.
      if (last && last.t === line.t && last.src === line.src && last.msg === line.msg) {
        return previous;
      }
      if (previous.length >= MAX_LINES) return [...previous.slice(previous.length + 1 - MAX_LINES), line];
      return [...previous, line];
    });
  }, []);

  /* Kết nối SSE: một kết nối cho mỗi cấp độ đang chọn, đóng hẳn khi đổi hoặc rời trang. */
  useEffect(() => {
    setLines([]);
    setConnection("connecting");
    setStreamNote(null);
    pinnedRef.current = true;

    let retry: number | undefined;
    let attempt = 0;
    const source = new EventSource(adminLogStreamUrl(level));

    const reopen = () => {
      attempt += 1;
      // Không để trình duyệt tự kết nối lại: nó làm mới ngay và phát lại phần đuôi.
      retry = window.setTimeout(() => setReconnect((value) => value + 1), Math.min(30000, 2000 * 2 ** attempt));
    };

    source.onopen = () => {
      attempt = 0;
      setConnection("live");
    };
    source.onmessage = (event) => {
      const frame = readFrame(event.data);
      if (frame.kind === "line") {
        append(frame.line);
        setConnection("live");
      } else if (frame.kind === "error") {
        setStreamNote(frame.message);
      }
    };
    source.onerror = () => {
      setConnection("lost");
      source.close();
      reopen();
    };

    return () => {
      if (retry !== undefined) window.clearTimeout(retry);
      source.close();
    };
  }, [level, append, reconnect]);

  /* Tài nguyên máy chủ: chỉ đọc, lấy lại mỗi 10 giây. */
  useEffect(() => {
    const timer = window.setInterval(() => void metrics.reload(), METRICS_EVERY_MS);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!autoScroll) return;
    const box = boxRef.current;
    if (box) box.scrollTop = box.scrollHeight;
  }, [lines, autoScroll]);

  const onScroll = () => {
    const box = boxRef.current;
    if (!box) return;
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 24;
    pinnedRef.current = atBottom;
    // Quản trị viên cuộn lên để đọc dòng cũ thì giữ nguyên vị trí, không kéo xuống nữa.
    if (!atBottom) setAutoScroll(false);
  };

  const loadHistory = async () => {
    setLoadingHistory(true);
    setHistoryError(null);
    try {
      const history = await getAdminLogs({ limit: HISTORY_LIMIT, level });
      setLines(keepLatest(history));
      if (autoScroll) {
        const box = boxRef.current;
        if (box) box.scrollTop = box.scrollHeight;
      }
    } catch (err) {
      setHistoryError(describeError(err));
    } finally {
      setLoadingHistory(false);
    }
  };

  const clearScreen = () => {
    setLines([]);
    setHistoryError(null);
    pinnedRef.current = true;
  };

  const data = metrics.data;
  const metricsFailed = data ? data.ok === false : false;
  const sandboxes = data?.sandboxes;
  const services = data?.services ?? [];

  return (
    <div className="space-y-4">
      <Panel
        title="Terminal nhật ký"
        hint="Chỉ đọc: đây là dòng log do backend và worker dọn dẹp tự ghi lại. Bảng quản trị không mở được shell trên máy chủ."
        action={
          <Badge
            tone={connection === "live" ? "success" : connection === "connecting" ? "neutral" : "danger"}
            title={
              connection === "live"
                ? "Luồng log đang kết nối"
                : connection === "connecting"
                  ? "Đang mở luồng log"
                  : "Trình duyệt sẽ tự thử kết nối lại; nếu lâu quá, hãy tải lại trang"
            }
          >
            {connection === "live"
              ? "Đang theo dõi"
              : connection === "connecting"
                ? "Đang kết nối…"
                : "Mất kết nối — hãy tải lại"}
          </Badge>
        }
      >
        <div className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-[minmax(0,16rem)_minmax(0,18rem)_auto]">
            <SelectField
              label="Lọc theo cấp độ"
              value={level}
              onChange={(value) => setLevel(value)}
              options={LEVEL_OPTIONS}
              hint="Đổi cấp độ sẽ mở lại luồng log với bộ lọc mới."
            />
            <SwitchField
              label="Tự cuộn"
              checked={autoScroll}
              onChange={(checked) => {
                setAutoScroll(checked);
                pinnedRef.current = checked;
              }}
              hint="Cuộn theo dòng mới nhất; cuộn lên để đọc là tự tắt."
            />
            <div className="flex flex-wrap items-end gap-2">
              <ToolbarButton onClick={clearScreen} disabled={lines.length === 0} title="Chỉ xoá màn hình, không xoá log trên máy chủ">
                <IconTrash size={13} />
                Xoá màn hình
              </ToolbarButton>
              <ToolbarButton onClick={() => void loadHistory()} disabled={loadingHistory} title={`Nạp ${HISTORY_LIMIT} dòng gần nhất`}>
                {loadingHistory ? <span aria-hidden="true" className="spinner" /> : <IconDownload size={13} />}
                Tải log cũ
              </ToolbarButton>
            </div>
          </div>

          {historyError ? <InlineMessage kind="error">{historyError}</InlineMessage> : null}
          {streamNote ? <InlineMessage kind="error">{streamNote}</InlineMessage> : null}

          <div
            ref={boxRef}
            onScroll={onScroll}
            role="log"
            aria-label="Dòng nhật ký theo thời gian thực"
            aria-live="polite"
            className="scroll-slim min-h-[24rem] max-h-[60vh] overflow-y-auto rounded-xl border border-line bg-code p-3 font-mono text-[0.72rem] leading-5"
          >
            {lines.length === 0 ? (
              <p className="text-faint">
                {connection === "live"
                  ? "Chưa có dòng log nào với bộ lọc này. Mọi dòng mới sẽ hiện xuống dưới."
                  : "Đang chờ luồng log từ máy chủ…"}
              </p>
            ) : (
              <ol className="space-y-1">
                {lines.map((line, index) => (
                  <li key={`${line.t}-${index}`} className="flex flex-wrap gap-x-2 gap-y-0.5">
                    <span className="shrink-0 tabular-nums text-faint">{clockOf(line.t)}</span>
                    <span
                      className={cn(
                        "min-w-[4.5rem] shrink-0 rounded bg-elevated px-1 text-center text-[0.65rem] font-semibold uppercase tracking-[0.06em]",
                        LEVEL_COLOR[line.lv] ?? "text-muted",
                      )}
                    >
                      {line.lv}
                    </span>
                    <span className="shrink-0 text-faint" title={line.src || undefined}>
                      {procLabel(line.proc)}
                    </span>
                    <span className="min-w-0 flex-1 break-words text-ink" title={line.src || undefined}>
                      {line.msg}
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </div>

          <p className="text-[0.7rem] text-faint">
            {formatNumber(lines.length)} dòng đang hiển thị trên màn hình · giữ tối đa {MAX_LINES} dòng ·
            bộ lọc: {level || "tất cả cấp độ"}
          </p>
        </div>
      </Panel>

      <Panel
        title="Tài nguyên máy chủ"
        hint="Đọc từ Sandbox Manager mỗi 10 giây — backend không chạy lệnh trên host."
        action={
          <ToolbarButton onClick={() => void metrics.reload()} disabled={metrics.loading} title="Cập nhật tài nguyên">
            <IconActivity size={13} />
            Cập nhật
          </ToolbarButton>
        }
      >
        {metrics.error && !data ? <InlineMessage kind="error">{metrics.error}</InlineMessage> : null}
        {metricsFailed ? (
          <InlineMessage kind="error">
            {data?.error ?? "Không đọc được tài nguyên máy chủ."}
          </InlineMessage>
        ) : null}

        <GaugeStrip metrics={data ?? null} />

        {services.length > 0 ? (
          <div className="mt-4 space-y-2">
            <p className="panel-title">Dịch vụ</p>
            <div className="flex flex-wrap gap-1.5">
              {services.map((service) => {
                const healthy = /ok|up|healthy|running/i.test(service.status);
                return (
                  <Badge
                    key={service.name}
                    tone={healthy ? "success" : "danger"}
                    title={`${service.name}: ${service.status}`}
                  >
                    <span className="font-mono">{service.name}</span>
                    <span>{serviceStatusLabel(service.status)}</span>
                  </Badge>
                );
              })}
            </div>
          </div>
        ) : null}

        {sandboxes ? (
          <p className="mt-3 break-words text-xs text-muted">
            Sandbox: Đang chạy {formatNumber(sandboxes.running)} / cap {formatNumber(sandboxes.cap)} · runtime{" "}
            <span className="font-mono text-ink">{sandboxes.runtime || "—"}</span>
            {sandboxes.runtime_available ? null : (
              <span className="ml-1 text-warning">(runtime cách ly không khả dụng)</span>
            )}
          </p>
        ) : null}
      </Panel>
    </div>
  );
}
