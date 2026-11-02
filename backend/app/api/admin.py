"""Admin dashboard API: totals, quotas, session control, audit.

Deliberately absent: any host shell, terminal, container exec or secret reader.
The admin surface can only read platform metrics and change platform records. The log
terminal is the same rule in another form: it streams what this application wrote about
itself, never the host's journal or another project's container output.
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import timedelta
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select

from app import logs as app_logs
from app import quota, usage
from app.ai import config as ai_config
from app.ai.provider import AIError, AIProvider
from app.config import settings
from app.models import (AiConfig, AiModel, AuditEvent, ChatSession, CleanupRun, Limits,
                        Message, Plan, ToolRun, UsageEvent, User, utcnow)
from app.sandbox.client import SandboxClient, SandboxError
from app.security import audit
from app.security.passwords import hash_password
from app.security.deps import (
    DB, csrf_protect, effective_limits, get_http, get_redis, get_sandbox, require_admin,
)
from app.sessions import lifecycle
from app.tools.executor import clean_text

router = APIRouter(prefix="/api/admin", tags=["admin"])

Admin = Annotated[User, Depends(require_admin)]

HEARTBEAT_S = 15.0


class AiBody(BaseModel):
    """Each field is optional; omitted fields keep their current value."""

    ai_base_url: str | None = Field(default=None, max_length=500)
    ai_model: str | None = Field(default=None, max_length=160)
    ai_max_tokens: int | None = Field(default=None, ge=256, le=32_000)
    ai_temperature: float | None = Field(default=None, ge=0, le=2)
    ai_json_mode: bool | None = None
    api_key: str | None = Field(default=None, max_length=400)


class CreateUserBody(BaseModel):
    email: str = Field(min_length=5, max_length=320)
    password: str = Field(min_length=8, max_length=200)
    role: str = "user"
    name: str = Field(default="", max_length=160)
    plan_id: str = Field(default="", max_length=32)


class UserPatch(BaseModel):
    """Every field is optional; omitted fields keep their current value.

    `password` is a reset, not a login: it is write-only, hashed here, and never read
    back. `quota` overrides the platform and plan limits for this one account.
    """

    is_active: bool | None = None
    role: str | None = None
    quota: dict[str, Any] | None = None
    plan_id: str | None = None
    password: str | None = Field(default=None, min_length=8, max_length=200)


@router.get("/overview")
async def overview(admin: Admin, db: DB, sandbox: Annotated[SandboxClient, Depends(get_sandbox)],
                   redis: Annotated[Any, Depends(get_redis)]) -> dict[str, Any]:
    users_total = int(await db.scalar(select(func.count(User.id))) or 0)
    sessions_active = await lifecycle.active_count(db)
    sessions_expired = int(await db.scalar(
        select(func.count(ChatSession.id)).where(ChatSession.status.in_(
            [lifecycle.STATUS_EXPIRED, lifecycle.STATUS_DELETED]))
    ) or 0)
    messages_today = int(await db.scalar(
        select(func.count(Message.id)).where(Message.created_at >= _midnight())
    ) or 0)
    tool_calls_total = int(await db.scalar(select(func.count(ToolRun.id))) or 0)
    denied_total = int(await db.scalar(
        select(func.count(ToolRun.id)).where(ToolRun.status == "denied")
    ) or 0)
    errored_total = int(await db.scalar(
        select(func.count(ToolRun.id)).where(ToolRun.status.in_(["error", "failed", "timeout"]))
    ) or 0)

    capacity: dict[str, Any] = {}
    runtime: dict[str, Any] = {}
    try:
        capacity = await sandbox.capacity()
        runtime = await sandbox.health()
    except SandboxError as exc:
        capacity = {"error": str(exc)[:200]}

    events = list(await db.scalars(
        select(AuditEvent).where(AuditEvent.kind.in_([
            "policy_denied", "login_failed", "sandbox_error", "tool_protocol_error",
            "model_protocol_error", "session_teardown", "agent_stopped", "orphan_gc",
        ])).order_by(AuditEvent.created_at.desc()).limit(15)
    ))
    cleanups = list(await db.scalars(
        select(CleanupRun).order_by(CleanupRun.created_at.desc()).limit(10)
    ))

    ai_row, ai_values = await ai_config.load(db)
    tokens_today = int(await db.scalar(
        select(func.coalesce(func.sum(UsageEvent.prompt_tokens
                                      + UsageEvent.completion_tokens), 0))
        .where(UsageEvent.created_at >= _midnight())) or 0)
    plans_active = int(await db.scalar(
        select(func.count(Plan.id)).where(Plan.is_active.is_(True))) or 0)
    models_active = int(await db.scalar(
        select(func.count(AiModel.id)).where(AiModel.is_active.is_(True))) or 0)

    return {
        "users_total": users_total,        "sessions_active": sessions_active,
        "sessions_expired": sessions_expired,
        "sandboxes_running": capacity.get("running", 0),
        "messages_today": messages_today,
        "tool_calls_total": tool_calls_total,
        "denied_calls_total": denied_total,
        "error_rate": round((errored_total + denied_total) / tool_calls_total, 3) if tool_calls_total else 0.0,
        "sandbox": {"runtime": settings.sandbox_runtime,
                    "runtime_available": runtime.get("runtime_available", False),
                    "cap": capacity.get("cap", settings.global_sandbox_cap)},
        "host": {
            "cpu_count": capacity.get("cpu_count"),
            "mem_used_mb": max(0, (capacity.get("mem_total_mb", 0) or 0) - (capacity.get("mem_available_mb", 0) or 0)),
            "mem_total_mb": capacity.get("mem_total_mb", 0),
            "mem_available_mb": capacity.get("mem_available_mb", 0),
            "disk_free_gb": capacity.get("disk_free_gb", 0),
            "disk_used_gb": capacity.get("disk_used_gb", 0),
            "disk_total_gb": capacity.get("disk_total_gb", 0),
        },
        "services": [
            {"name": "database", "status": await _db_status(db)},
            {"name": "redis", "status": await _redis_status(redis)},
            {"name": "sandbox-manager", "status": "ok" if runtime.get("status") == "ok" else "error"},
            {"name": "cleanup-worker", "status": await _worker_status(redis)},
        ],
        "security_events": [{"id": e.id, "kind": e.kind, "user_id": e.user_id,
                             "session_id": e.session_id, "detail": e.detail,
                             "created_at": e.created_at.isoformat()} for e in events],
        "cleanup_runs": [{"id": c.id, "sessions_closed": c.sessions_closed,
                          "sandboxes_destroyed": c.sandboxes_destroyed,
                          "bytes_freed": c.bytes_freed, "error": c.error,
                          "created_at": c.created_at.isoformat()} for c in cleanups],
        "limits": await effective_limits(db),
        "ai": ai_config.public(ai_row, ai_values),
        "tokens_today": tokens_today,
        "plans_active": plans_active,
        "models_active": models_active,
    }


@router.get("/users")
async def users(admin: Admin, db: DB) -> dict[str, Any]:
    rows = list(await db.scalars(select(User).order_by(User.created_at.desc()).limit(500)))
    plans = {p.id: p for p in await db.scalars(select(Plan))}
    counts = dict((await db.execute(
        select(ChatSession.owner_id, func.count(ChatSession.id)).group_by(ChatSession.owner_id)
    )).all())
    active_counts = dict((await db.execute(
        select(ChatSession.owner_id, func.count(ChatSession.id))
        .where(ChatSession.status == "ACTIVE", ChatSession.expires_at > utcnow())
        .group_by(ChatSession.owner_id)
    )).all())
    tokens = await usage.month_usage_by_users(db, [r.id for r in rows])
    return {"users": [{"id": u.id, "email": u.email, "name": u.name, "role": u.role,
                       "is_active": u.is_active, "quota": u.quota,
                       "plan_id": u.plan_id,
                       "plan_name": plans[u.plan_id].name if u.plan_id in plans else "",
                       "sessions": counts.get(u.id, 0),
                       "sessions_active": active_counts.get(u.id, 0),
                       "month_tokens": tokens.get(u.id, 0),
                       "created_at": u.created_at.isoformat()} for u in rows]}


@router.post("/users", status_code=201)
async def create_user(body: CreateUserBody, request: Request, admin: Admin, db: DB,
                      user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    """Admin-side account creation. There is deliberately no public self-signup."""
    email = body.email.lower().strip()
    if "@" not in email or len(email) > 320:
        raise HTTPException(status_code=400, detail={"code": "bad_email",
                                                    "message": "Email không hợp lệ."})
    if body.role not in {"user", "admin"}:
        raise HTTPException(status_code=400, detail={"code": "bad_role",
                                                    "message": "Vai trò không hợp lệ."})
    if await db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail={"code": "email_exists",
                                                    "message": "Email đã được sử dụng."})
    try:
        password_hash = hash_password(body.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "weak_password",
                                                    "message": str(exc)}) from exc
    plan_id = body.plan_id.strip()
    if plan_id and await db.get(Plan, plan_id) is None:
        raise HTTPException(status_code=404, detail={"code": "plan_not_found",
                                                    "message": "Không tìm thấy gói này."})
    created = User(email=email, name=body.name, role=body.role, is_active=True,
                   password_hash=password_hash, quota={}, plan_id=plan_id or None)
    db.add(created)
    await db.commit()
    await audit.record(db, "admin_user_created", user_id=admin.id, ip=audit.client_ip(request),
                       detail={"email": email, "role": body.role})
    return {"user": {"id": created.id, "email": created.email, "name": created.name,
                     "role": created.role, "is_active": created.is_active}}


@router.patch("/users/{user_id}")
async def patch_user(user_id: str, body: UserPatch, request: Request, admin: Admin, db: DB,
                     user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    target = await db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                    "message": "Không tìm thấy người dùng."})
    if body.role is not None:
        if body.role not in {"user", "admin"}:
            raise HTTPException(status_code=400, detail={"code": "bad_role",
                                                        "message": "Vai trò không hợp lệ."})
        if target.id == admin.id and body.role != "admin":
            raise HTTPException(status_code=400, detail={"code": "self_demotion",
                                                        "message": "Không thể tự hạ quyền của mình."})
        target.role = body.role
    if body.is_active is not None:
        if target.id == admin.id and not body.is_active:
            raise HTTPException(status_code=400, detail={"code": "self_disable",
                                                        "message": "Không thể tự khoá tài khoản của mình."})
        target.is_active = body.is_active
    if body.quota is not None:
        try:
            target.quota = quota.check(body.quota)
        except quota.LimitError as exc:
            raise HTTPException(status_code=400, detail={"code": "bad_quota",
                                                        "message": str(exc)}) from exc
    if body.plan_id is not None:
        plan_id = body.plan_id.strip()
        if plan_id:
            if await db.get(Plan, plan_id) is None:
                raise HTTPException(status_code=404, detail={"code": "plan_not_found",
                                                            "message": "Không tìm thấy gói này."})
            target.plan_id = plan_id
        else:
            target.plan_id = None
    if body.password is not None:
        if target.id == admin.id:
            raise HTTPException(status_code=400, detail={"code": "self_password",
                                                         "message": "Hãy đổi mật khẩu của bạn "
                                                                   "trong trang tài khoản."})
        try:
            target.password_hash = hash_password(body.password)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"code": "weak_password",
                                                        "message": str(exc)}) from exc
    await db.commit()
    await audit.record(db, "admin_user_updated", user_id=admin.id, ip=audit.client_ip(request),
                       detail={"target": target.id,
                               "fields": sorted(body.model_dump(exclude_none=True))})
    return {"ok": True, "user": {"id": target.id, "email": target.email, "role": target.role,
                                 "is_active": target.is_active, "quota": target.quota,
                                 "plan_id": target.plan_id}}


@router.get("/sessions")
async def sessions(admin: Admin, db: DB, status: str = "") -> dict[str, Any]:
    clause = ChatSession.status == status if status else ChatSession.expires_at > utcnow()
    rows = list(await db.scalars(
        select(ChatSession).where(clause).order_by(ChatSession.created_at.desc()).limit(200)
    ))
    emails = {u.id: u.email for u in await db.scalars(
        select(User).where(User.id.in_([r.owner_id for r in rows] or [""])))}
    return {"sessions": [{"id": r.id, "owner_email": emails.get(r.owner_id, ""),
                          "title": r.title, "status": r.status,
                          "created_at": r.created_at.isoformat(),
                          "expires_at": r.expires_at.isoformat(),
                          "remaining_seconds": lifecycle.seconds_left(r),
                          "has_sandbox": bool(r.sandbox_id)} for r in rows]}


@router.post("/sessions/{session_id}/close")
async def close_session(session_id: str, request: Request, admin: Admin, db: DB,
                        sandbox: Annotated[SandboxClient, Depends(get_sandbox)],
                        user: Annotated[User, Depends(csrf_protect)],
                        redis: Annotated[Any, Depends(get_redis)]) -> dict[str, Any]:
    session = await db.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                    "message": "Không tìm thấy phiên."})
    result = await lifecycle.teardown(db, sandbox, session, reason="admin_closed",
                                      user_id=admin.id, redis=redis)
    await audit.record(db, "admin_session_closed", user_id=admin.id, session_id=session.id,
                       ip=audit.client_ip(request))
    return {"ok": True, **result}


@router.get("/limits")
async def get_limits(admin: Admin, db: DB) -> dict[str, Any]:
    stored = await db.scalar(select(Limits).where(Limits.id == 1))
    return {"limits": await effective_limits(db),
            "platform": quota.overlay(quota.defaults(), stored.values if stored else None),
            "schema": [{"key": key, "label": quota.LABELS[key], "min": quota.RANGES[key][0],
                        "max": quota.RANGES[key][1], "unit": quota.UNITS.get(key, ""),
                        "sandbox": key in quota.SANDBOX_KEYS}
                       for key in quota.ALL_KEYS]}


@router.put("/limits")
async def put_limits(body: dict[str, Any], request: Request, admin: Admin, db: DB,
                     user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    """Platform-wide limits. Keys the dashboard does not send keep their stored value,
    so a form that only edits two fields cannot reset the rest to defaults."""
    try:
        changed = quota.check(body)
    except quota.LimitError as exc:
        raise HTTPException(status_code=400, detail={"code": "bad_limit",
                                                    "message": str(exc)}) from exc
    if not changed:
        raise HTTPException(status_code=400, detail={"code": "bad_limit",
                                                    "message": "Không có giới hạn nào để lưu."})
    row = await db.get(Limits, 1)
    if row is None:
        row = Limits(id=1, values=quota.defaults())
        db.add(row)
    merged = quota.overlay(row.values or {}, changed)
    row.values = merged
    row.updated_at = utcnow()
    await db.commit()
    await audit.record(db, "admin_limits_updated", user_id=admin.id, ip=audit.client_ip(request),
                       detail=changed)
    return {"ok": True, "limits": merged}


@router.get("/ai")
async def get_ai(admin: Admin, db: DB) -> dict[str, Any]:
    row, values = await ai_config.load(db)
    return {"ai": ai_config.public(row, values)}


@router.put("/ai")
async def put_ai(body: AiBody, request: Request, admin: Admin, db: DB,
                 user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    """Admin-tunable AI settings. The API key is write-only: it is never returned."""
    row = await db.get(AiConfig, 1)
    if row is None:
        row = AiConfig(id=1, values={})
        db.add(row)
    stored = dict(row.values) if isinstance(row.values, dict) else {}
    changed: list[str] = []
    for key in ai_config.AI_KEYS:
        value = getattr(body, key)
        if value is None:
            continue
        try:
            stored[key] = ai_config.coerce(key, value)
        except (ai_config.ConfigError, ValueError) as exc:
            raise HTTPException(status_code=400, detail={"code": "bad_ai_value",
                                                        "message": str(exc)}) from exc
        changed.append(key)
    if body.api_key is not None:
        key_value = body.api_key.strip()
        if len(key_value) > 400:
            raise HTTPException(status_code=400, detail={"code": "bad_ai_value",
                                                        "message": "API key quá dài."})
        row.api_key = key_value
        changed.append("api_key" if key_value else "api_key_cleared")
    row.values = stored
    row.updated_at = utcnow()
    await db.commit()
    await audit.record(db, "admin_ai_updated", user_id=admin.id, ip=audit.client_ip(request),
                       detail={"fields": sorted(changed),
                               "base_url_host": _host(stored.get("ai_base_url", "")),
                               "model": stored.get("ai_model", "")})
    values = dict(await ai_config.effective(db))
    fresh = await db.get(AiConfig, 1)
    return {"ok": True, "ai": ai_config.public(fresh, values)}


@router.post("/ai/test")
async def test_ai(request: Request, admin: Admin, db: DB,
                  client: Annotated[httpx.AsyncClient, Depends(get_http)],
                  user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    """One tiny completion against the stored settings, so a bad edit shows up here
    instead of in the middle of a user's turn."""
    values = await ai_config.effective(db)
    if not values["ai_base_url"] or not values["ai_api_key"]:
        return {"ok": False, "message": "Chưa cấu hình đường dẫn AI hoặc API key."}
    values["ai_max_tokens"] = 16
    values["ai_timeout"] = ai_config.PROBE_DEADLINE_S
    provider = AIProvider(client, values)
    started = time.monotonic()
    try:
        completion = await asyncio.wait_for(
            provider.complete([{"role": "user", "content": "Trả lời đúng một từ: OK"}]),
            timeout=ai_config.PROBE_DEADLINE_S,
        )
    except asyncio.TimeoutError:
        await audit.record(db, "admin_ai_tested", user_id=admin.id, ip=audit.client_ip(request),
                           detail={"ok": False, "model": values["ai_model"],
                                   "error": f"Hết thời gian chờ {int(ai_config.PROBE_DEADLINE_S)}s"})
        return {"ok": False, "message": ai_config.PROBE_TIMEOUT_MESSAGE}
    except AIError as exc:
        await audit.record(db, "admin_ai_tested", user_id=admin.id, ip=audit.client_ip(request),
                           detail={"ok": False, "model": values["ai_model"],
                                   "error": str(exc)[:200]})
        return {"ok": False, "message": str(exc)[:300]}
    latency = int((time.monotonic() - started) * 1000)
    await audit.record(db, "admin_ai_tested", user_id=admin.id, ip=audit.client_ip(request),
                       detail={"ok": True, "model": values["ai_model"], "latency_ms": latency})
    return {"ok": True, "latency_ms": latency, "reply": clean_text(completion.text, 120)}


@router.get("/audit")
async def audit_log(admin: Admin, db: DB, limit: int = 100, kind: str = "") -> dict[str, Any]:
    limit = max(1, min(limit, 500))
    clause = AuditEvent.kind == kind if kind else AuditEvent.id.is_not(None)
    rows = list(await db.scalars(
        select(AuditEvent).where(clause).order_by(AuditEvent.created_at.desc()).limit(limit)
    ))
    emails = {u.id: u.email for u in await db.scalars(
        select(User).where(User.id.in_([r.user_id for r in rows if r.user_id] or [""])))}
    return {"events": [{"id": r.id, "kind": r.kind, "user_email": emails.get(r.user_id or "", ""),
                        "session_id": r.session_id, "ip": r.ip, "detail": r.detail,
                        "created_at": r.created_at.isoformat()} for r in rows]}


@router.get("/stats")
async def stats(admin: Admin, db: DB, days: int = 14) -> dict[str, Any]:
    """Daily series for the home charts, plus the few tables a dashboard needs.

    Everything is counted from our own tables for a fixed number of calendar days;
    days with no traffic are still returned so the chart cannot silently drop them.
    """
    days = max(2, min(days, 90))
    since = _midnight() - timedelta(days=days - 1)
    sessions = await _daily(db, ChatSession.created_at, since)
    messages = await _daily(db, Message.created_at, since)
    user_messages = await _daily(db, Message.created_at, since, Message.role == "user")
    runs = await _daily(db, ToolRun.created_at, since)
    denials = await _daily(db, ToolRun.created_at, since, ToolRun.status == "denied")
    errors = await _daily(db, ToolRun.created_at, since,
                          ToolRun.status.in_(["error", "failed", "timeout"]))
    tokens = await _daily_sum(db, since)

    calendar = [(since + timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(days)]
    series = [{"day": day,
               "sessions": sessions.get(day, 0), "messages": messages.get(day, 0),
               "user_messages": user_messages.get(day, 0), "tool_calls": runs.get(day, 0),
               "denials": denials.get(day, 0), "errors": errors.get(day, 0),
               "tokens": tokens.get(day, 0)} for day in calendar]

    tools = (await db.execute(
        select(ToolRun.tool, func.count(ToolRun.id),
               func.coalesce(func.sum(case((ToolRun.status == "denied", 1), else_=0)), 0))
        .where(ToolRun.created_at >= since)
        .group_by(ToolRun.tool).order_by(func.count(ToolRun.id).desc()).limit(8)
    )).all()
    spend = (await db.execute(
        select(UsageEvent.user_id,
               func.coalesce(func.sum(UsageEvent.prompt_tokens), 0),
               func.coalesce(func.sum(UsageEvent.completion_tokens), 0))
        .where(UsageEvent.created_at >= since)
        .group_by(UsageEvent.user_id).order_by(
            (func.coalesce(func.sum(UsageEvent.prompt_tokens), 0)
             + func.coalesce(func.sum(UsageEvent.completion_tokens), 0)).desc())
        .limit(8)
    )).all()
    emails = {u.id: u.email for u in await db.scalars(
        select(User).where(User.id.in_([row[0] for row in spend if row[0]] or [""])))}
    return {
        "days": days, "since": since.isoformat(), "series": series,
        "totals": {
            "sessions": sum(sessions.values()), "messages": sum(messages.values()),
            "user_messages": sum(user_messages.values()), "tool_calls": sum(runs.values()),
            "denials": sum(denials.values()), "errors": sum(errors.values()),
            "tokens": sum(tokens.values()),
            "estimated_days": len([day for day in tokens if day]),
        },
        "top_tools": [{"tool": name, "calls": int(calls), "denied": int(denied)}
                      for name, calls, denied in tools],
        "top_users": [{"user_id": user_id, "email": emails.get(user_id or "", ""),
                       "tokens": int(prompt + done)} for user_id, prompt, done in spend],
    }


@router.get("/metrics")
async def metrics(admin: Admin, db: DB,
                  sandbox: Annotated[SandboxClient, Depends(get_sandbox)],
                  redis: Annotated[Any, Depends(get_redis)]) -> dict[str, Any]:
    """Live host and service gauges for the log terminal footer.

    Numbers come from the Sandbox Manager, which already runs on the host: the backend
    has no /proc access of its own and no Docker socket.
    """
    try:
        cap = await sandbox.capacity()
        runtime = await sandbox.health()
    except SandboxError as exc:
        return {"ok": False, "error": str(exc)[:200]}
    total_mb = int(cap.get("mem_total_mb", 0) or 0)
    available_mb = int(cap.get("mem_available_mb", 0) or 0)
    return {
        "ok": True,
        "cpu": {"percent": float(cap.get("cpu_pct", 0) or 0), "cores": cap.get("cpu_count", 0),
                "load_1m": cap.get("load_1m", 0)},
        "memory": {"total_mb": total_mb, "available_mb": available_mb,
                   "used_mb": max(0, total_mb - available_mb),
                   "percent": round(100 * (total_mb - available_mb) / total_mb, 1) if total_mb else 0},
        "disk": {"total_gb": cap.get("disk_total_gb", 0), "used_gb": cap.get("disk_used_gb", 0),
                 "free_gb": cap.get("disk_free_gb", 0)},
        "sandboxes": {"running": cap.get("running", 0), "total": cap.get("total", 0),
                      "cap": cap.get("cap", settings.global_sandbox_cap),
                      "runtime": settings.sandbox_runtime,
                      "runtime_available": runtime.get("runtime_available", False)},
        "services": [
            {"name": "database", "status": await _db_status(db)},
            {"name": "redis", "status": await _redis_status(redis)},
            {"name": "sandbox-manager", "status": "ok" if runtime.get("status") == "ok" else "error"},
            {"name": "cleanup-worker", "status": await _worker_status(redis)},
        ],
    }


@router.get("/logs")
async def logs_recent(admin: Admin, redis: Annotated[Any, Depends(get_redis)],
                      limit: int = 200, level: str = "") -> dict[str, Any]:
    if level and level not in app_logs.LEVELS:
        raise HTTPException(status_code=400, detail={"code": "bad_level",
                                                    "message": "Cấp độ log không hợp lệ."})
    return {"lines": await app_logs.tail(redis, limit, level)}


@router.get("/logs/stream")
async def logs_stream(admin: Admin, request: Request,
                      redis: Annotated[Any, Depends(get_redis)], level: str = "") -> StreamingResponse:
    """Replays the buffer, then pushes new lines as they arrive.

    The browser's EventSource cannot attach a header, so this route authenticates with
    the same session cookie every other endpoint uses and is read-only — CSRF does not
    apply to it, and it changes nothing.
    """
    async def feed():
        for entry in await app_logs.tail(redis, 80, level):
            yield f"data: {json.dumps({'type': 'line', **entry}, ensure_ascii=False)}\n\n"
        pubsub = redis.pubsub()
        try:
            await pubsub.subscribe(app_logs.CHANNEL)
        except Exception:  # noqa: BLE001 - redis down: the buffer above is still shown
            yield "data: {\"type\": \"error\", \"message\": \"Redis không khả dụng.\"}\n\n"
            return
        try:
            while not await request.is_disconnected():
                try:
                    message = await pubsub.get_message(ignore_subscribe_messages=True,
                                                       timeout=HEARTBEAT_S)
                except Exception:  # noqa: BLE001 - connection lost: end the stream
                    break
                if message is None:
                    yield ": ping\n\n"
                    continue
                try:
                    entry = json.loads(message["data"])
                except (TypeError, ValueError):
                    continue
                if level and entry.get("lv") != level:
                    continue
                yield f"data: {json.dumps({'type': 'line', **entry}, ensure_ascii=False)}\n\n"
        finally:
            try:
                await pubsub.unsubscribe(app_logs.CHANNEL)
                await pubsub.aclose()
            except Exception:  # noqa: BLE001
                pass

    return StreamingResponse(feed(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no",
                                      "Connection": "keep-alive"})


def _midnight():
    now = utcnow()
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


async def _daily(db: DB, column: Any, since: Any, *conditions: Any) -> dict[str, int]:
    """Count rows per calendar day since `since`, keyed by YYYY-MM-DD."""
    day = func.date_trunc("day", column)
    rows = (await db.execute(
        select(day, func.count()).where(column >= since, *conditions).group_by(day)
    )).all()
    return {_day_key(stamp): int(count) for stamp, count in rows}


async def _daily_sum(db: DB, since: Any) -> dict[str, int]:
    day = func.date_trunc("day", UsageEvent.created_at)
    rows = (await db.execute(
        select(day, func.coalesce(func.sum(UsageEvent.prompt_tokens), 0),
               func.coalesce(func.sum(UsageEvent.completion_tokens), 0))
        .where(UsageEvent.created_at >= since).group_by(day)
    )).all()
    return {_day_key(stamp): int(prompt + done) for stamp, prompt, done in rows}


def _day_key(stamp: Any) -> str:
    return stamp.strftime("%Y-%m-%d") if hasattr(stamp, "strftime") else str(stamp)[:10]


async def _db_status(db: DB) -> str:
    try:
        await db.scalar(select(func.count(User.id)))
        return "ok"
    except Exception:  # noqa: BLE001
        return "error"


async def _redis_status(redis: Any) -> str:
    try:
        await redis.ping()
        return "ok"
    except Exception:  # noqa: BLE001
        return "error"


async def _worker_status(redis: Any) -> str:
    try:
        heartbeat = await redis.get("cleanup:heartbeat")
        if not heartbeat:
            return "unknown"
        return "ok" if (utcnow().timestamp() - float(heartbeat)) < 180 else "stale"
    except Exception:  # noqa: BLE001
        return "unknown"


def _host(base: str) -> str:
    for scheme in ("https://", "http://"):
        if base.startswith(scheme):
            return base[len(scheme):].split("/")[0][:120]
    return ""
