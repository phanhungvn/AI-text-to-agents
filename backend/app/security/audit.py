"""Append-only audit trail for security-relevant events."""
from __future__ import annotations

from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditEvent

KINDS = (
    "login_ok", "login_failed", "logout", "account_disabled_hit", "rate_limited",
    "session_created", "session_expired", "session_closed", "session_close_failed",
    "tool_denied", "tool_executed", "tool_failed", "upload", "download",
    "admin_action", "limits_changed", "cleanup", "sandbox_created", "sandbox_destroyed",
    "sandbox_error", "capacity_denied",
)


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
    db.add(AuditEvent(
        kind=kind[:48],
        user_id=user_id,
        session_id=session_id,
        ip=ip[:64],
        detail=_safe(detail or {}),
    ))
    await db.commit()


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
