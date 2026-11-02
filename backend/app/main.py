"""Agent Studio backend entrypoint.

Composition root: database, redis, sandbox client, policy engine and routers.
Nothing in this process executes user code; it only authorises and proxies work
to the Sandbox Manager.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Any

import httpx
import redis.asyncio as aioredis
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.api import admin, auth, chat, files, health, sessions
from app.config import settings
from app.db import engine
from app.models import Limits, User, utcnow
from app.sandbox.client import SandboxClient, SandboxError
from app.security.passwords import hash_password
from app.security.policy import PolicyEngine

log = logging.getLogger("agentstudio")
STRONG_RUNTIMES = {"runsc", "kata", "firecracker", "gvisor"}


def _error(status: int, code: str, message: str, **extra: Any) -> JSONResponse:
    """One error shape for the whole API; ``extra`` carries machine-readable detail.

    A throttle also repeats its wait in a Retry-After header so plain HTTP clients
    and proxies can honour it without parsing the body.
    """
    headers = {"Retry-After": str(extra["retry_after"])} if "retry_after" in extra else None
    return JSONResponse({"error": {"code": code, "message": message, **extra}},
                        status_code=status, headers=headers)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    # httpx logs every outbound call in English; the useful trail (AI call, sandbox call)
    # is already in the audit table, so keep the stream to our own Vietnamese lines.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    app.state.redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    app.state.http = httpx.AsyncClient(timeout=settings.ai_timeout, follow_redirects=False,
                                      limits=httpx.Limits(max_connections=50))
    app.state.sandbox = SandboxClient(settings.sandbox_manager_url, settings.sandbox_manager_token,
                                      app.state.http)
    app.state.policy = PolicyEngine(execution_allowed=not settings.require_strong_runtime)

    await bootstrap(app.state)
    log.info("Backend đã khởi động — runtime cách ly=%s, model=%s, AI %s",
             settings.sandbox_runtime, settings.ai_model or "(trống)",
             "đã cấu hình" if settings.ai_base_url and settings.ai_api_key else "CHƯA cấu hình")
    monitor = asyncio.create_task(_isolation_monitor(app))
    try:
        yield
    finally:
        monitor.cancel()
        await app.state.http.aclose()
        await app.state.redis.aclose()
        await engine.dispose()


async def bootstrap(state: Any) -> None:
    """Idempotent startup: limits row and the admin account from environment values."""
    from app.db import SessionLocal

    async with SessionLocal() as db:
        if await db.scalar(select(Limits).where(Limits.id == 1)) is None:
            db.add(Limits(id=1, values={
                "memory_mb": settings.memory_mb, "cpu": settings.cpu_limit,
                "pids": settings.pids_limit, "workspace_mb": settings.workspace_mb,
                "command_timeout_s": settings.command_timeout_s,
                "max_agent_steps": settings.max_agent_steps,
                "max_concurrent_sandboxes": settings.max_concurrent_sandboxes,
                "max_upload_mb": settings.max_upload_mb,
                "session_ttl_hours": settings.session_ttl_hours,
            }))
            await db.commit()

        existing = await db.scalar(select(User).where(User.email == settings.admin_email.lower()))
        if existing is None and settings.admin_password:
            if len(settings.admin_password) < 12:
                log.warning("ADMIN_PASSWORD quá ngắn (<12 ký tự) — bỏ qua việc tạo tài khoản admin.")
            else:
                db.add(User(id=_new_id(), email=settings.admin_email.lower(), name="Quản trị viên",
                            password_hash=hash_password(settings.admin_password), role="admin",
                            is_active=True, created_at=utcnow()))
                await db.commit()
                log.info("Đã tạo tài khoản admin %s", settings.admin_email.lower())
        elif existing is not None and existing.role != "admin":
            existing.role = "admin"
            await db.commit()


def _new_id() -> str:
    import uuid

    return uuid.uuid4().hex


async def _isolation_monitor(app: FastAPI) -> None:
    """Re-evaluate the isolation runtime so locked code execution can reopen itself."""
    while True:
        try:
            info = await app.state.sandbox.health()
            allowed = bool(info.get("runtime_available")) and settings.sandbox_runtime in STRONG_RUNTIMES
            if not settings.require_strong_runtime:
                allowed = True
            app.state.policy = PolicyEngine(execution_allowed=allowed)
            app.state.isolation_strong = allowed
        except Exception as exc:  # noqa: BLE001 - keep monitoring even when the manager is down
            app.state.policy = PolicyEngine(execution_allowed=not settings.require_strong_runtime)
            app.state.isolation_strong = False
            log.warning("Không kiểm tra được runtime cách ly: %s", type(exc).__name__)
        await asyncio.sleep(60)


app = FastAPI(title="Agent Studio API", docs_url=None, redoc_url=None, openapi_url=None,
              lifespan=lifespan)

if settings.origins:
    app.add_middleware(
        CORSMiddleware, allow_origins=settings.origins, allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["X-CSRF-Token"],
        max_age=600,
    )


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    if request.scope.get("scheme") == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.exception_handler(HTTPException)
async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail
    if isinstance(detail, dict):
        extra = {key: value for key, value in detail.items() if key not in ("code", "message")}
        return _error(exc.status_code, str(detail.get("code", "error")),
                      str(detail.get("message", ""))[:500], **extra)
    if exc.status_code == 401:
        return _error(401, "unauthenticated", "Bạn cần đăng nhập.")
    return _error(exc.status_code, "error", str(detail)[:500])


@app.exception_handler(RequestValidationError)
async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    first = exc.errors()[0] if exc.errors() else {}
    loc = ".".join(str(part) for part in first.get("loc", ())[1:]) or "body"
    return _error(400, "invalid_request", f"Tham số '{loc}' không hợp lệ.")


@app.exception_handler(SandboxError)
async def sandbox_handler(_: Request, exc: SandboxError) -> JSONResponse:
    status = exc.status if exc.status in (403, 404, 409, 413, 503) else 502
    return _error(status, exc.code, str(exc)[:500])


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception) -> JSONResponse:
    log.exception("Lỗi chưa được xử lý ở tầng API: %s", type(exc).__name__)
    return _error(500, "internal_error", "Có lỗi xảy ra. Vui lòng thử lại.")


app.include_router(health.router)
app.include_router(auth.router)
app.include_router(sessions.router)
app.include_router(chat.router)
app.include_router(files.session_router)
app.include_router(files.token_router)
app.include_router(admin.router)
