"""Chat session CRUD and sandbox status for the owner of each session."""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.models import ChatSession, Message, ToolRun, User, utcnow
from app.sandbox.client import SandboxClient
from app.security import audit
from app.security.deps import (
    DB, csrf_protect, current_user, effective_limits, get_redis, get_sandbox, load_active_session,
)
from app.sessions import lifecycle

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


class CreateSessionBody(BaseModel):
    title: str = Field(default="", max_length=120)


async def session_view(session: ChatSession, db: DB, message_count: int | None = None,
                       sandbox_state: str | None = None) -> dict[str, Any]:
    if message_count is None:
        message_count = int(await db.scalar(
            select(func.count(Message.id)).where(Message.session_id == session.id)
        ) or 0)
    return {
        "id": session.id,
        "title": session.title,
        "status": session.status,
        "created_at": session.created_at.isoformat(),
        "expires_at": session.expires_at.isoformat(),
        "remaining_seconds": lifecycle.seconds_left(session),
        "last_used_at": session.last_used_at.isoformat(),
        "sandbox_state": sandbox_state or ("none" if not session.sandbox_id else "unknown"),
        "message_count": message_count,
    }


@router.get("")
async def list_sessions(user: Annotated[User, Depends(current_user)], db: DB) -> dict[str, Any]:
    rows = list(await db.scalars(
        select(ChatSession).where(ChatSession.owner_id == user.id)
        .order_by(ChatSession.last_used_at.desc()).limit(200)
    ))
    # ChunkedIteratorResult is not directly iterable here (asyncpg buffers it in chunks),
    # so materialise the rows first instead of handing the result to dict().
    count_rows = (await db.execute(
        select(Message.session_id, func.count(Message.id))
        .where(Message.session_id.in_([r.id for r in rows] or [""])).group_by(Message.session_id)
    )).all()
    counts = {session_id: total for session_id, total in count_rows}
    return {"sessions": [await session_view(r, db, counts.get(r.id, 0)) for r in rows]}


@router.post("", status_code=201)
async def create_session(
    body: CreateSessionBody,
    request: Request,
    response: Response,
    user: Annotated[User, Depends(csrf_protect)],
    db: DB,
) -> dict[str, Any]:
    limits = await effective_limits(db, user)
    active = int(await db.scalar(
        select(func.count(ChatSession.id)).where(ChatSession.owner_id == user.id,
                                                 ChatSession.status == "ACTIVE",
                                                 ChatSession.expires_at > utcnow())
    ) or 0)
    per_user_cap = int(limits["max_sessions"])
    if active >= per_user_cap:
        raise HTTPException(status_code=503, detail={
            "code": "capacity_full", "cap": per_user_cap, "active": active,
            "message": f"Bạn đã có {active} đoạn chat đang mở (giới hạn {per_user_cap}). "
                       "Hãy đóng bớt đoạn chat cũ."})

    session = await lifecycle.create_session(db, user, body.title.strip() or "Cuộc trò chuyện mới",
                                             int(limits["session_ttl_hours"]))
    await audit.record(db, "session_created", user_id=user.id, session_id=session.id,
                       ip=audit.client_ip(request))
    response.status_code = 201
    return {"session": await session_view(session, db, 0, "none")}


async def _owned(session_id: str, user: User, db: DB) -> ChatSession:
    return await load_active_session(session_id, user, db)


@router.get("/{session_id}")
async def get_session(session_id: str, user: Annotated[User, Depends(current_user)], db: DB,
                      sandbox: Annotated[SandboxClient, Depends(get_sandbox)]) -> dict[str, Any]:
    session = await _owned(session_id, user, db)
    messages = list(await db.scalars(
        select(Message).where(Message.session_id == session.id).order_by(Message.created_at)
    ))
    stats = await sandbox.stats(session.id) if session.sandbox_id else {"state": "none"}
    limits = await effective_limits(db, user)
    runs = list(await db.scalars(
        select(ToolRun).where(ToolRun.session_id == session.id).order_by(ToolRun.created_at)
    ))
    return {
        "session": await session_view(session, db, len(messages), stats.get("state", "none")),
        "tasks": [{"call_id": r.call_id, "tool": r.tool, "step": r.step, "status": r.status,
                   "exit_code": r.exit_code, "duration_ms": r.duration_ms, "artifacts": r.artifacts,
                   "policy": r.policy_decision, "reason": r.policy_reason,
                   "created_at": r.created_at.isoformat()} for r in runs][-100:],
        "messages": [{"id": m.id, "role": m.role, "content": m.content, "meta": m.meta,
                      "created_at": m.created_at.isoformat()} for m in messages],
        "sandbox": {"state": stats.get("state", "none"), "limits": _client_limits(limits),
                    "stats": stats.get("stats", {}), "created": stats.get("created")},
        "remaining_seconds": lifecycle.seconds_left(session),
    }


@router.delete("/{session_id}")
async def delete_session(
    session_id: str,
    request: Request,
    user: Annotated[User, Depends(csrf_protect)],
    db: DB,
    sandbox: Annotated[SandboxClient, Depends(get_sandbox)],
    redis: Annotated[Any, Depends(get_redis)],
) -> dict[str, Any]:
    session = await _owned(session_id, user, db)
    await lifecycle.teardown(db, sandbox, session, reason="user_deleted", user_id=user.id,
                             redis=redis)
    await audit.record(db, "session_deleted", user_id=user.id, session_id=session.id,
                       ip=audit.client_ip(request))
    return {"ok": True, "closed": True}


@router.get("/{session_id}/sandbox")
async def sandbox_status(session_id: str, user: Annotated[User, Depends(current_user)], db: DB,
                         sandbox: Annotated[SandboxClient, Depends(get_sandbox)]) -> dict[str, Any]:
    session = await _owned(session_id, user, db)
    stats = await sandbox.stats(session.id) if session.sandbox_id else {"state": "none"}
    limits = await effective_limits(db, user)
    return {
        "state": stats.get("state", "none"),
        "limits": _client_limits(limits),
        "stats": stats.get("stats", {}) | {"disk_kb": stats.get("disk_kb", 0)},
        "created_at": stats.get("created"),
        "expires_at": session.expires_at.isoformat(),
        "remaining_seconds": lifecycle.seconds_left(session),
    }


def _client_limits(limits: dict[str, Any]) -> dict[str, Any]:
    return {
        "memory_mb": limits["memory_mb"], "cpu": limits["cpu"], "pids": limits["pids"],
        "workspace_mb": limits["workspace_mb"], "command_timeout_s": limits["command_timeout_s"],
        "max_agent_steps": limits["max_agent_steps"], "session_ttl_hours": limits["session_ttl_hours"],
        "max_upload_mb": limits["max_upload_mb"],
    }
