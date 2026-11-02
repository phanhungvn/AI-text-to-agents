"""Authentication, authorization and session-ownership dependencies."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any

import redis.asyncio as aioredis
from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_db
from app.models import ChatSession, Limits, User
from app.sandbox.client import SandboxClient
from app.security.tokens import Principal, TokenError, decode_session_token, verify_csrf

DB = Annotated[AsyncSession, Depends(get_db)]


def get_redis(request: Request) -> aioredis.Redis:
    return request.app.state.redis


def get_sandbox(request: Request) -> SandboxClient:
    return request.app.state.sandbox


def get_http(request: Request) -> httpx.AsyncClient:
    return request.app.state.http


def principal_from_request(request: Request) -> Principal | None:
    token = request.cookies.get("studio_session", "")
    if not token:
        return None
    try:
        return decode_session_token(token)
    except TokenError:
        return None


async def current_user(
    request: Request,
    db: DB,
    redis: Annotated[aioredis.Redis, Depends(get_redis)],
) -> User:
    principal = principal_from_request(request)
    if principal is None:
        raise HTTPException(status_code=401, detail={"code": "unauthenticated",
                                                    "message": "Bạn cần đăng nhập."})
    try:
        if await redis.exists(f"revoked|{principal.user_id}|{principal.jti}"):
            raise HTTPException(status_code=401, detail={"code": "unauthenticated",
                                                        "message": "Phiên đăng nhập đã hết hạn."})
    except HTTPException:
        raise
    except Exception:
        # Revocation store unavailable: fail closed rather than trust a stale token.
        raise HTTPException(status_code=503, detail={"code": "capacity_full",
                                                    "message": "Dịch vụ tạm thời không khả dụng."})
    user = await db.scalar(select(User).where(User.id == principal.user_id))
    if user is None:
        raise HTTPException(status_code=401, detail={"code": "unauthenticated",
                                                    "message": "Tài khoản không còn tồn tại."})
    if not user.is_active:
        raise HTTPException(status_code=403, detail={"code": "account_disabled",
                                                     "message": "Tài khoản đã bị khoá."})
    return user


async def require_admin(user: Annotated[User, Depends(current_user)]) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail={"code": "forbidden",
                                                    "message": "Cần quyền quản trị."})
    return user


def csrf_protect(
    user: Annotated[User, Depends(current_user)],
    # The trailing Header() call matters: a bare Header class is not a marker and
    # FastAPI would silently read this as an unrelated query parameter.
    x_csrf_token: Annotated[str, Header()] = "",
) -> User:
    if not verify_csrf(user.id, x_csrf_token):
        raise HTTPException(status_code=403, detail={"code": "csrf_failed",
                                                    "message": "CSRF token không hợp lệ."})
    return user


async def load_active_session(
    session_id: str,
    user: User,
    db: AsyncSession,
) -> ChatSession:
    """Fetch a session the caller owns. Ownership is never taken from the client.

    The TTL is checked on every read: once the deadline passes, no endpoint serves
    the session — not even to its owner or an admin. The UI learns about it from the
    410 body and from the session list, so an expired session stays write- and
    read-locked while the cleanup scheduler finishes the teardown.
    """
    session = await db.scalar(select(ChatSession).where(ChatSession.id == session_id))
    if session is None or (session.owner_id != user.id and user.role != "admin"):
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                    "message": "Không tìm thấy phiên làm việc."})
    if session.expires_at <= datetime.now(timezone.utc):
        if session.status not in ("EXPIRED", "DELETED", "CLOSING"):
            session.status = "EXPIRED"
            await db.commit()
        raise HTTPException(status_code=410, detail={"code": "session_expired",
                                                    "message": EXPIRED_MESSAGE})
    return session


EXPIRED_MESSAGE = (
    "Phiên làm việc đã kết thúc sau 24 giờ. "
    "Môi trường tạm thời và các file của phiên đã được xóa."
)


async def effective_limits(db: AsyncSession) -> dict[str, Any]:
    stored = await db.scalar(select(Limits).where(Limits.id == 1))
    values: dict[str, Any] = {
        "memory_mb": settings.memory_mb,
        "cpu": settings.cpu_limit,
        "pids": settings.pids_limit,
        "workspace_mb": settings.workspace_mb,
        "command_timeout_s": settings.command_timeout_s,
        "max_agent_steps": settings.max_agent_steps,
        "max_concurrent_sandboxes": settings.max_concurrent_sandboxes,
        "max_upload_mb": settings.max_upload_mb,
        "session_ttl_hours": settings.session_ttl_hours,
    }
    if stored and isinstance(stored.values, dict):
        for key, value in stored.values.items():
            if key in values and isinstance(value, (int, float)) and value > 0:
                values[key] = value
    return values
