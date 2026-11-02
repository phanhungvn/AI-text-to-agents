"""Unauthenticated health probe used by the reverse proxy and the handover check."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from sqlalchemy import func, select

from app.config import settings
from app.db import engine
from app.models import AiConfig, User, utcnow

router = APIRouter(tags=["health"])


@router.get("/api/health")
async def health(request: Request) -> dict[str, Any]:
    database = "ok"
    ai_key_in_db = False
    try:
        async with engine.connect() as conn:
            await conn.execute(select(func.count(User.id)))
            stored = await conn.scalar(select(AiConfig).where(AiConfig.id == 1))
            ai_key_in_db = bool(stored and stored.api_key)
    except Exception:  # noqa: BLE001
        database = "error"

    redis_state = "ok"
    try:
        await request.app.state.redis.ping()
    except Exception:  # noqa: BLE001
        redis_state = "error"

    sandbox_state = "unknown"
    runtime_available = False
    try:
        info = await request.app.state.sandbox.health()
        sandbox_state = "ok"
        runtime_available = bool(info.get("runtime_available"))
    except Exception:  # noqa: BLE001
        sandbox_state = "error"

    strong_isolation = runtime_available and settings.sandbox_runtime in {"runsc", "kata", "firecracker"}
    return {
        "status": "ok" if database == "ok" else "degraded",
        "version": "1.0.0",
        "time": utcnow().isoformat(),
        "sandbox_runtime": settings.sandbox_runtime,
        "sandbox_isolation": "strong" if strong_isolation else "restricted",
        "checks": {"database": database, "redis": redis_state, "sandbox_manager": sandbox_state},
        "ai_configured": ai_key_in_db or bool(settings.ai_api_key),
    }


@router.get("/api/health/code-execution")
async def code_execution_policy(request: Request) -> dict[str, Any]:
    """Whether untrusted code may run at all, per the isolation requirement."""
    try:
        info = await request.app.state.sandbox.health()
        available = bool(info.get("runtime_available"))
    except Exception:  # noqa: BLE001
        available = False
    strong = available and settings.sandbox_runtime in {"runsc", "kata", "firecracker"}
    return {
        "untrusted_code_execution": "enabled" if strong else "locked",
        "runtime": settings.sandbox_runtime,
        "reason": None if strong else (
            "Runtime cách ly mạnh không khả dụng nên thực thi mã người dùng đã bị khoá."
        ),
    }
