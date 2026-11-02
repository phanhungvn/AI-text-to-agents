"""Authentication, authorization and session-ownership dependencies."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any

import redis.asyncio as aioredis
from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import quota
from app.config import settings
from app.db import get_db
from app.models import ChatSession, Limits, Plan, User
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


async def effective_limits(db: AsyncSession, user: User | None = None) -> dict[str, Any]:
    """Limits for this caller, from four layers.

    Environment default, then the plan's promises, then the platform row an admin edits,
    then that user's own quota. The platform row is applied *after* the plan for sandbox
    keys because memory, CPU and per-account capacity are real hardware: a marketing
    package cannot raise them. Account keys are the opposite — a paid plan is precisely
    how a user gets more rooms than the default — so the plan is applied last there. An
    explicit per-user quota still beats both, and any value outside its allowed range is
    dropped instead of clamped: a stale number must not silently become the ceiling a
    sandbox is built with.
    """
    stored = await db.scalar(select(Limits).where(Limits.id == 1))
    plan_limits = None
    plan_id = getattr(user, "plan_id", None) if user is not None else None
    if plan_id:
        plan = await db.get(Plan, plan_id)
        if plan is not None and plan.is_active:
            plan_limits = plan.limits
    values = quota.overlay(quota.defaults(), plan_limits, only=quota.SANDBOX_KEYS)
    values = quota.overlay(values, stored.values if stored else None)
    values = quota.overlay(values, plan_limits, only=quota.ACCOUNT_KEYS)
    if user is not None:
        values = quota.overlay(values, user.quota)
    return values
