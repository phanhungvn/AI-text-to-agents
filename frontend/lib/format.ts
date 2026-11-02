import {
  ApiError,
  SESSION_EXPIRED_MESSAGE,
  type AuditDetail,
  type ErrorCode,
  type Limits,
  type SandboxState,
  type SessionStatus,
  type ToolStatus,
} from "./api";

/* ------------------------------------------------------------ Vietnamese copy */

export const UI = {
  brand: "Agent Studio",
  tagline: "Không gian làm việc cho AI Agent",
  running: "đang chạy",
  success: "thành công",
  failed: "lỗi",
  denied: "bị từ chối",
  pending: "đang chờ",
  expiredSession: SESSION_EXPIRED_MESSAGE,
};

export const ERROR_MESSAGES: Record<ErrorCode, string> = {
  unauthenticated: "Bạn chưa đăng nhập hoặc phiên đăng nhập đã hết hạn.",
  forbidden: "Bạn không có quyền thực hiện thao tác này.",
  csrf_failed: "Phiên bảo mật bị từ chối. Hãy tải lại trang và thử lại.",
  not_found: "Không tìm thấy dữ liệu yêu cầu.",
  session_expired: SESSION_EXPIRED_MESSAGE,
  too_large: "File vượt quá giới hạn 25 MB.",
  unsupported_type: "Định dạng file không được hỗ trợ.",
  path_not_allowed: "Đường dẫn file không được phép truy cập.",
  policy_denied: "Thao tác bị từ chối bởi chính sách an toàn.",
  rate_limited: "Bạn thao tác quá nhanh. Vui lòng chờ một chút rồi thử lại.",
  capacity_full: "Hệ thống đang quá tải. Vui lòng thử lại sau.",
  token_budget_exceeded: "Bạn đã dùng hết ngân sách token của tháng này.",
  session_limit_reached: "Bạn đã mở đủ số đoạn chat tối đa của gói đang dùng.",
  ai_unavailable: "Mô hình AI hiện không khả dụng. Vui lòng thử lại sau ít phút.",
  network_error: "Không thể kết nối tới máy chủ. Vui lòng kiểm tra mạng và thử lại.",
  invalid_response: "Nhận được phản hồi không hợp lệ từ máy chủ.",
  aborted: "Yêu cầu đã bị hủy.",
  unknown: "Đã xảy ra lỗi không xác định.",
};

export function describeError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.code === "rate_limited" && err.retryAfter && err.retryAfter > 0) {
      return `Bạn thao tác quá nhanh. Vui lòng thử lại sau ${err.retryAfter} giây.`;
    }
    return ERROR_MESSAGES[err.code] ?? err.message ?? ERROR_MESSAGES.unknown;
  }
  if (err instanceof Error) return err.message || ERROR_MESSAGES.unknown;
  return ERROR_MESSAGES.unknown;
}

/* ------------------------------------------------------------ formatting */

export function formatBytes(bytes: number | undefined | null): string {
  if (bytes == null || !Number.isFinite(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes / 1024;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  return `${value.toFixed(value >= 100 ? 0 : 1)} ${units[unitIndex]}`;
}

export function formatKb(kb: number | undefined | null): string {
  if (kb == null || !Number.isFinite(kb)) return "—";
  return formatBytes(kb * 1024);
}

export function formatDuration(ms: number | undefined | null): string {
  if (ms == null || !Number.isFinite(ms)) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  const totalSeconds = Math.round(ms / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  if (minutes < 60) return `${minutes}m ${seconds}s`;
  const hours = Math.floor(minutes / 60);
  return `${hours}h ${minutes % 60}m`;
}

/** HH:MM:SS (or D ngày) countdown from remaining seconds. */
export function formatCountdown(totalSeconds: number): string {
  const seconds = Math.max(0, Math.floor(totalSeconds));
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const rest = seconds % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  const clock = `${pad(hours)}:${pad(minutes)}:${pad(rest)}`;
  return days > 0 ? `${days} ngày ${clock}` : clock;
}

export function formatRelativeTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const then = new Date(iso).getTime();
  if (!Number.isFinite(then)) return "—";
  const diffSeconds = Math.round((Date.now() - then) / 1000);
  if (diffSeconds < 0) return "vừa xong";
  if (diffSeconds < 60) return `${diffSeconds} giây trước`;
  if (diffSeconds < 3600) return `${Math.floor(diffSeconds / 60)} phút trước`;
  if (diffSeconds < 86400) return `${Math.floor(diffSeconds / 3600)} giờ trước`;
  const days = Math.floor(diffSeconds / 86400);
  if (days < 30) return `${days} ngày trước`;
  return new Date(then).toLocaleDateString("vi-VN");
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("vi-VN", { hour12: false });
}

export function truncate(text: string, max = 120): string {
  if (text.length <= max) return text;
  return `${text.slice(0, Math.max(0, max - 1)).trimEnd()}…`;
}

export function prettyJson(value: unknown, maxChars = 2000): string {
  let text: string;
  try {
    text = JSON.stringify(value ?? {}, null, 2) ?? "{}";
  } catch {
    text = String(value ?? "{}");
  }
  return text.length > maxChars ? `${text.slice(0, maxChars)}\n… (đã rút gọn)` : text;
}

export function fileExtension(path: string): string {
  const name = path.split("/").pop() ?? path;
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : "";
}

export function fileName(path: string): string {
  return path.split("/").pop() || path;
}

/* ------------------------------------------------------------ label maps */

export function toolStatusLabel(status: ToolStatus | "running"): string {
  switch (status) {
    case "running":
      return UI.running;
    case "ok":
      return UI.success;
    case "error":
      return UI.failed;
    case "denied":
      return UI.denied;
  }
}

export function sessionStatusLabel(status: SessionStatus): string {
  switch (status) {
    case "ACTIVE":
      return "đang hoạt động";
    case "CLOSING":
      return "đang đóng";
    case "EXPIRED":
      return "đã hết hạn";
    case "DELETED":
      return "đã xóa";
  }
}

export function sandboxStateLabel(state: SandboxState | undefined): string {
  switch (state ?? "none") {
    case "none":
      return "chưa khởi tạo";
    case "running":
      return "đang chạy";
    case "stopped":
      return "đã dừng";
    case "destroyed":
      return "đã hủy";
  }
}

// Audit rows are written with machine keys; the admin UI shows them in Vietnamese and
// keeps the raw key available for filtering.
const AUDIT_KIND_LABELS: Record<string, string> = {
  admin_limits_updated: "Cập nhật giới hạn",
  admin_ai_updated: "Cập nhật cấu hình AI",
  admin_ai_tested: "Kiểm tra kết nối AI",
  admin_session_closed: "Đóng phiên (quản trị)",
  admin_user_created: "Tạo tài khoản",
  admin_user_updated: "Cập nhật tài khoản",
  admin_plan_created: "Tạo gói sử dụng",
  admin_plan_updated: "Cập nhật gói sử dụng",
  admin_plan_deleted: "Xoá gói sử dụng",
  admin_coupon_created: "Tạo mã giảm giá",
  admin_coupon_updated: "Cập nhật mã giảm giá",
  admin_coupon_deleted: "Xoá mã giảm giá",
  admin_site_updated: "Cập nhật cài đặt website",
  admin_model_created: "Thêm model AI",
  admin_model_updated: "Cập nhật model AI",
  admin_model_deleted: "Xoá model AI",
  admin_model_tested: "Kiểm tra model AI",
  agent_stopped: "Dừng agent",
  artifacts_unverified: "File báo cáo không tồn tại",
  ai_error: "Lỗi gọi AI",
  file_downloaded: "Tải file",
  file_read: "Đọc file",
  file_uploaded: "Up file",
  internal_error: "Lỗi hệ thống",
  login_failed: "Đăng nhập thất bại",
  login_rate_limited: "Đăng nhập bị giới hạn",
  login_success: "Đăng nhập thành công",
  logout: "Đăng xuất",
  message_received: "Nhận tin nhắn",
  model_protocol_error: "Mẫu trả lời sai định dạng",
  orphan_gc: "Dọn sandbox mồ côi",
  policy_denied: "Chính sách từ chối",
  sandbox_error: "Lỗi sandbox",
  session_created: "Tạo phiên",
  session_deleted: "Xoá phiên",
  session_teardown: "Dọn phiên",
  stop_failed: "Dừng thất bại",
  tool_protocol_error: "Lệnh công cụ sai định dạng",
};

export function auditKindLabel(kind: string): string {
  return AUDIT_KIND_LABELS[kind] ?? kind;
}

/**
 * One readable line from an audit event's detail.
 *
 * The backend stores detail as a JSON object, so rendering it straight would crash
 * React; nested values fall back to compact JSON rather than dropping information.
 */
export function auditDetailText(detail: AuditDetail | undefined | null): string {
  if (!detail) return "";
  if (typeof detail === "string") return detail;
  const flat = Object.entries(detail)
    .filter(([, value]) => value !== null && value !== "" && typeof value !== "object")
    .slice(0, 4)
    .map(([key, value]) => `${key}=${String(value)}`);
  if (flat.length > 0) return flat.join(" · ");
  const text = Object.keys(detail).length === 0 ? "" : JSON.stringify(detail);
  return truncate(text, 140);
}

export function serviceStatusLabel(status: string): string {
  const map: Record<string, string> = {
    ok: "ổn định",
    up: "đang chạy",
    healthy: "ổn định",
    running: "đang chạy",
    error: "có lỗi",
    down: "không phản hồi",
    stale: "chậm phản hồi",
  };
  return map[status.toLowerCase()] ?? status;
}

export function limitLabel(key: string): string {
  const map: Record<string, string> = {
    memory_mb: "RAM mỗi phiên",
    cpu: "Số lõi CPU",
    pids: "Số tiến trình",
    workspace_mb: "Dung lượng làm việc",
    command_timeout_s: "Thời gian tối đa/lệnh",
    max_agent_steps: "Số bước agent",
    max_concurrent_sandboxes: "Sandbox chạy đồng thời",
    max_upload_mb: "Kích thước tải lên",
    session_ttl_hours: "Tuổi thọ phiên",
    max_sessions: "Số đoạn chat đồng thời",
    messages_per_hour: "Tin nhắn mỗi giờ",
    monthly_tokens: "Ngân sách token mỗi tháng",
  };
  return map[key] ?? key.replace(/_/g, " ");
}

export function formatLimitValue(key: string, value: number | string | boolean): string {
  if (typeof value !== "number") return String(value);
  switch (key) {
    case "memory_mb":
    case "workspace_mb":
    case "max_upload_mb":
      return `${formatNumber(value)} MB`;
    case "cpu":
      return `${value} lõi`;
    case "command_timeout_s":
      return `${value} giây`;
    case "session_ttl_hours":
      return `${value} giờ`;
    case "monthly_tokens":
      return `${formatNumber(value)} token`;
    case "pids":
    case "max_agent_steps":
    case "max_concurrent_sandboxes":
    case "max_sessions":
    case "messages_per_hour":
      return String(value);
    default:
      return String(value);
  }
}

export function limitsToRows(limits: Limits | undefined): Array<{ key: string; label: string; value: string }> {
  if (!limits) return [];
  const preferred = [
    "memory_mb",
    "cpu",
    "pids",
    "workspace_mb",
    "command_timeout_s",
    "max_agent_steps",
    "max_concurrent_sandboxes",
    "max_upload_mb",
    "session_ttl_hours",
    "max_sessions",
    "messages_per_hour",
    "monthly_tokens",
  ];
  const keys = Object.keys(limits).sort((a, b) => {
    const ai = preferred.indexOf(a);
    const bi = preferred.indexOf(b);
    return (ai === -1 ? 99 : ai) - (bi === -1 ? 99 : bi);
  });
  return keys
    .filter((key) => {
      const value = limits[key];
      return value !== undefined && value !== null;
    })
    .map((key) => ({
      key,
      label: limitLabel(key),
      value: formatLimitValue(key, limits[key] as number | string | boolean),
    }));
}

/* ------------------------------------------------------------ dashboard formats */

export function formatNumber(value: number | undefined | null): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return value.toLocaleString("vi-VN");
}

/** Prices in the catalog are Vietnamese đồng, stored as whole numbers. */
export function formatVnd(value: number | undefined | null): string {
  if (value == null || !Number.isFinite(value)) return "—";
  if (value === 0) return "Miễn phí";
  return `${value.toLocaleString("vi-VN")} ₫`;
}

/** 1 234 567 -> 1,2 Tr — keeps a dashboard column narrow without losing the scale. */
export function formatCompact(value: number | undefined | null): string {
  if (value == null || !Number.isFinite(value)) return "—";
  const units: Array<[number, string]> = [
    [1_000_000_000, "Tỉ"],
    [1_000_000, "Tr"],
    [1_000, "K"],
  ];
  for (const [size, suffix] of units) {
    if (Math.abs(value) >= size) return `${(value / size).toFixed(1).replace(",", ".")} ${suffix}`;
  }
  return String(Math.round(value));
}

/** 2026-11-02 -> 02/11 — the axis label a 14-day chart can actually show. */
export function dayLabel(isoDay: string): string {
  const parts = isoDay.split("-");
  if (parts.length !== 3) return isoDay;
  return `${parts[2]}/${parts[1]}`;
}

export function percentOf(value: number, total: number): number {
  if (!Number.isFinite(value) || !Number.isFinite(total) || total <= 0) return 0;
  return Math.min(100, Math.max(0, (value / total) * 100));
}
