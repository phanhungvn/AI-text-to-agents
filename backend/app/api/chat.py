"""Chat turn endpoints: the SSE agent run and the stop switch.

The browser talks to this route only. Everything it can ask for is re-validated
here: ownership, TTL, rate limits, one in-flight run per session, then the policy
engine before any tool executes.
"""
from __future__ import annotations

import asyncio
import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from app.agents.orchestrator import Orchestrator, StopRequested
from app import usage
from app.ai import models
from app.ai.provider import AIError, AIProvider
from app.db import SessionLocal
from app.models import ChatSession, Message, User, new_id, utcnow
from app.sandbox.client import SandboxClient
from app.security import audit
from app.security.deps import (
    DB, csrf_protect, effective_limits, get_redis, get_sandbox, load_active_session,
)
from app.security.ratelimit import RateLimiter
from app.tools.executor import ToolExecutor

router = APIRouter(prefix="/api/sessions", tags=["chat"])

RUN_LOCK_TTL_S = 15 * 60
CANCEL_KEY_TTL_S = 120
HEARTBEAT_S = 15


class MessageBody(BaseModel):
    content: str = Field(min_length=1, max_length=32_000)
    # A catalogue id chosen in the picker — never a URL, never a key.
    model_id: str = Field(default="", max_length=32)


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"data: {json.dumps({'type': event, **data}, ensure_ascii=False, default=str)}\n\n"


async def _history(db: DB, session_id: str, exclude_id: str) -> list[dict[str, str]]:
    rows = list(await db.scalars(
        select(Message).where(Message.session_id == session_id).order_by(Message.created_at)
    ))
    out: list[dict[str, str]] = []
    for row in rows:
        if row.id == exclude_id:
            continue
        if row.role == "user":
            out.append({"role": "user", "content": row.content})
        elif row.role == "assistant" and (row.meta or {}).get("kind") == "final":
            out.append({"role": "assistant", "content": row.content})
    return out[-24:]


@router.post("/{session_id}/messages")
async def stream_message(
    session_id: str,
    body: MessageBody,
    request: Request,
    user: Annotated[User, Depends(csrf_protect)],
    db: DB,
    sandbox: Annotated[SandboxClient, Depends(get_sandbox)],
    redis: Annotated[Any, Depends(get_redis)],
) -> StreamingResponse:
    session = await load_active_session(session_id, user, db)
    limits = await effective_limits(db, user)

    budget = int(limits["monthly_tokens"])
    if budget > 0:
        spent = await usage.tokens_since(db, user.id, usage.month_start())
        if spent >= budget:
            raise HTTPException(status_code=429, detail={
                "code": "token_budget_exceeded", "budget": budget, "spent": spent,
                "message": f"Hạn mức token tháng của bạn ({budget:,} token) đã hết. "
                           "Hãy liên hệ quản trị viên để nâng gói."})

    limiter = RateLimiter(redis, db)
    hourly = int(limits["messages_per_hour"])
    allowed, retry_after = await limiter.hit(f"msg|{user.id}", hourly, 3_600)
    if not allowed:
        raise HTTPException(status_code=429, detail={
            "code": "rate_limited", "retry_after": retry_after,
            "message": "Bạn gửi tin nhắn quá nhanh. Hãy chờ một chút."})

    run_key = f"run|{session.id}"
    try:
        acquired = await redis.set(run_key, user.id, nx=True, ex=RUN_LOCK_TTL_S)
    except Exception:  # noqa: BLE001 - no redis means no lock; prefer a serialised run anyway
        acquired = True
    if not acquired:
        raise HTTPException(status_code=409, detail={
            "code": "run_in_progress",
            "message": "Agent vẫn đang chạy yêu cầu trước. Hãy bấm Dừng trước."})

    user_message = Message(id=new_id(), session_id=session.id, role="user",
                           content=body.content, meta={"kind": "user"})
    db.add(user_message)
    session.last_used_at = utcnow()
    await db.commit()
    await audit.record(db, "message_received", user_id=user.id, session_id=session.id,
                       ip=audit.client_ip(request), detail={"chars": len(body.content)})

    history = await _history(db, session.id, exclude_id=user_message.id)
    # The picker only ever sends an id from the admin catalogue; resolve() falls back to
    # the global AI configuration when it is empty or no longer active.
    ai_values, _ = await models.resolve(db, body.model_id)
    provider = AIProvider(request.app.state.http, ai_values)
    executor = ToolExecutor(sandbox, limits)
    agent = Orchestrator(provider, executor, request.app.state.policy, limits, redis)
    run_id = new_id()

    queue: asyncio.Queue[str | None] = asyncio.Queue()
    session_ref = session
    session_id_value = session.id

    async def runner() -> None:
        # The handler's own session is closed the moment it returns the streaming
        # response, while this task keeps working for the whole turn. Running a query on
        # a borrowed session makes asyncpg fail with "another operation is in progress",
        # so the turn opens and closes the session it alone uses.
        run_db = SessionLocal()
        stop_reason = "final"

        async def emit(event: str, data: dict[str, Any]) -> None:
            payload = dict(data)
            if event == "final":
                # History reloads meta.artifacts straight back into the download chips, so
                # the stored row has to carry the same shape the live stream sent. A bare
                # path string there renders an empty chip and breaks the download.
                artifacts = [{"rel_path": str(item.get("rel_path", "")),
                              "size": int(item.get("size") or 0),
                              "mime": str(item.get("mime", ""))}
                             for item in payload.get("artifacts", []) if isinstance(item, dict)]
                stored = Message(id=new_id(), session_id=session_id_value, role="assistant",
                                 content=payload.get("text", ""),
                                 meta={"kind": "final", "artifacts": artifacts,
                                       "steps": payload.get("steps"), "run_id": run_id,
                                       "model": ai_values["ai_label"],
                                       "tokens": int(payload.get("tokens") or 0),
                                       "tokens_estimated": bool(payload.get("tokens_estimated"))})
                run_db.add(stored)
                await run_db.commit()
                payload["message_id"] = stored.id
            await queue.put(_sse(event, payload))

        try:
            result = await agent.run_turn(
                session=session_ref, run_id=run_id, user_id=user.id, user_text=body.content,
                history=history, db=run_db, emit=emit, ip=audit.client_ip(request),
            )
            stop_reason = {"final": "final", "max_steps": "max_steps",
                           "protocol_error": "error"}.get(result.status, "final")
            await queue.put(_sse("done", {"stop_reason": stop_reason, "run_id": run_id}))
        except StopRequested as exc:
            await queue.put(_sse("error", {"code": "cancelled", "message": str(exc)}))
            await queue.put(_sse("done", {"stop_reason": "cancelled", "run_id": run_id}))
        except AIError as exc:
            await audit.record(run_db, "ai_error", user_id=user.id, session_id=session_id_value,
                               ip=audit.client_ip(request), detail={"message": str(exc)[:300]})
            await queue.put(_sse("error", {"code": exc.code, "message": str(exc)}))
            await queue.put(_sse("done", {"stop_reason": "error", "run_id": run_id}))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the stream must always terminate
            await audit.record(run_db, "internal_error", user_id=user.id,
                               session_id=session_id_value, ip=audit.client_ip(request),
                               detail={"message": f"{type(exc).__name__}: {exc}"[:300]})
            await queue.put(_sse("error", {"code": "internal_error",
                                           "message": "Có lỗi xảy ra khi xử lý yêu cầu."}))
            await queue.put(_sse("done", {"stop_reason": "error", "run_id": run_id}))
        finally:
            try:
                await redis.delete(run_key)
                await redis.delete(f"cancel|{session_id_value}")
            except Exception:  # noqa: BLE001
                pass
            try:
                await run_db.execute(
                    update(ChatSession).where(ChatSession.id == session_id_value)
                    .values(last_used_at=utcnow())
                )
                await run_db.commit()
            finally:
                await run_db.close()
            await queue.put(None)

    task = asyncio.create_task(runner())

    async def stream():
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_S)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                if item is None:
                    break
                yield item
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no",
                 "Connection": "keep-alive", "X-Session-Id": session.id},
    )


@router.post("/{session_id}/stop")
async def stop_run(
    session_id: str,
    request: Request,
    user: Annotated[User, Depends(csrf_protect)],
    db: DB,
    sandbox: Annotated[SandboxClient, Depends(get_sandbox)],
    redis: Annotated[Any, Depends(get_redis)],
) -> dict[str, Any]:
    session = await load_active_session(session_id, user, db)
    try:
        await redis.setex(f"cancel|{session.id}", CANCEL_KEY_TTL_S, "stop")
    except Exception:  # noqa: BLE001 - the sandbox kill still happens
        pass
    killed = False
    if session.sandbox_id:
        try:
            await sandbox.cancel_running(session.id)
            killed = True
        except Exception as exc:  # noqa: BLE001
            await audit.record(db, "stop_failed", user_id=user.id, session_id=session.id,
                               ip=audit.client_ip(request), detail={"error": str(exc)[:200]})
    await audit.record(db, "agent_stopped", user_id=user.id, session_id=session.id,
                       ip=audit.client_ip(request), detail={"sandbox_restarted": killed})
    return {"ok": True, "cancelled_sandbox_processes": killed}


