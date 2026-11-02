"""Append-only audit trail for security-relevant events."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditEvent

log = logging.getLogger("agentstudio.audit")

KINDS = (
    "login_ok", "login_failed", "logout", "account_disabled_hit", "rate_limited",
    "session_created", "session_expired", "session_closed", "session_close_failed",
    "tool_denied", "tool_executed", "tool_failed", "upload", "download",
    "admin_action", "limits_changed", "cleanup", "sandbox_created", "sandbox_destroyed",
    "sandbox_error", "capacity_denied",
)

# Every kind the platform records, phrased in Vietnamese. The admin log terminal shows
# these lines, so a new kind without a label here would read as a bare identifier.
LABELS = {
    "login_success": "Đăng nhập thành công",
    "login_failed": "Đăng nhập thất bại",
    "login_rate_limited": "Chặn đăng nhập vì quá nhiều lần thử",
    "logout": "Đăng xuất",
    "session_created": "Tạo phiên làm việc",
    "session_deleted": "Người dùng xoá phiên",
    "session_teardown": "Huỷ phiên và dọn môi trường",
    "message_received": "Nhận tin nhắn",
    "agent_stopped": "Người dùng bấm dừng agent",
    "stop_failed": "Không dừng được agent",
    "ai_error": "Lỗi khi gọi AI",
    "model_protocol_error": "Mô hình trả về định dạng sai",
    "tool_protocol_error": "Định dạng lời gọi công cụ không hợp lệ",
    "policy_denied": "Chính sách từ chối lời gọi công cụ",
    "artifacts_unverified": "Mô hình nêu file không có thật",
    "sandbox_error": "Lỗi sandbox",
    "orphan_gc": "Dọn sandbox mồ côi",
    "internal_error": "Lỗi nội bộ",
    "file_uploaded": "Tải file lên",
    "file_downloaded": "Tải file xuống",
    "file_read": "Đọc file",
    "admin_user_created": "Tạo người dùng",
    "admin_user_updated": "Cập nhật người dùng",
    "admin_limits_updated": "Đổi giới hạn nền tảng",
    "admin_ai_updated": "Đổi cấu hình AI",
    "admin_ai_tested": "Thử kết nối AI",
    "admin_session_closed": "Quản trị viên đóng phiên",
    "admin_plan_created": "Tạo gói sử dụng",
    "admin_plan_updated": "Cập nhật gói sử dụng",
    "admin_plan_deleted": "Xoá gói sử dụng",
    "admin_coupon_created": "Tạo mã giảm giá",
    "admin_coupon_updated": "Cập nhật mã giảm giá",
    "admin_coupon_deleted": "Xoá mã giảm giá",
    "admin_site_updated": "Cập nhật cài đặt website",
    "admin_model_created": "Thêm model AI",
    "admin_model_updated": "Cập nhật model AI",
    "admin_model_deleted": "Xoá model AI",
    "admin_model_tested": "Thử model AI",
}

WARNINGS = {
    "login_failed", "login_rate_limited", "policy_denied", "sandbox_error", "ai_error",
    "internal_error", "model_protocol_error", "tool_protocol_error", "artifacts_unverified",
    "session_close_failed", "stop_failed",
}


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        # Only the first hop is used and it is never trusted for authorization,
        # only for audit readability.
        return forwarded.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "")[:64]


async def record(
    db: AsyncSession,
    kind: str,
    *,
    user_id: str | None = None,
    session_id: str | None = None,
    ip: str = "",
    detail: dict[str, Any] | None = None,
) -> None:
    safe = _safe(detail or {})
    db.add(AuditEvent(
        kind=kind[:48],
        user_id=user_id,
        session_id=session_id,
        ip=ip[:64],
        detail=safe,
    ))
    await db.commit()
    # The same event, in the admin's live log terminal. Reading it from the row we just
    # wrote means the two views of an event cannot drift apart.
    log.log(logging.WARNING if kind in WARNINGS else logging.INFO, "%s%s%s",
            LABELS.get(kind, kind), f" — phiên {session_id}" if session_id else "",
            f" — {_brief(safe)}" if safe else "")


def _brief(detail: Any) -> str:
    if isinstance(detail, dict):
        return " ".join(f"{key}={_short(item)}" for key, item in list(detail.items())[:4])
    return _short(detail)


def _short(value: Any) -> str:
    if isinstance(value, (dict, list)):
        return str(value)[:60]
    return str(value)[:60]


def _safe(value: Any) -> Any:
    """Never persist secrets or oversized blobs in the audit log."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if any(token in key.lower() for token in ("password", "token", "secret", "key", "cookie")):
                cleaned[key] = "[redacted]"
            elif isinstance(item, str) and len(item) > 500:
                cleaned[key] = item[:500] + "…"
            else:
                cleaned[key] = _safe(item)
        return cleaned
    if isinstance(value, list):
        return [_safe(item) for item in value[:50]]
    return value
