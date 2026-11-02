"""Session lifecycle: creation, isolation identity, TTL teardown and orphan GC."""
from __future__ import annotations

import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Artifact, ChatSession, JobRecord, Message, ToolRun, User, new_id, utcnow
from app.sandbox.client import SandboxClient, SandboxError
from app.security import audit
from app.security.deps import EXPIRED_MESSAGE

log = logging.getLogger("agentstudio.sessions")

UID_MIN, UID_MAX = 10_000, 60_000
REVOKED_SESSION_TTL_S = 60 * 60 * 26
# How recently a sandbox must have run a command for the orphan sweep to leave it alone.
ORPHAN_GRACE_S = int(os.environ.get("ORPHAN_GRACE_S", "90"))
STATUS_ACTIVE = "ACTIVE"
STATUS_CLOSING = "CLOSING"
STATUS_EXPIRED = "EXPIRED"
STATUS_DELETED = "DELETED"


async def next_sandbox_uid(db: AsyncSession) -> int:
    """A per-session numeric uid so the host filesystem can enforce isolation."""
    used = set(await db.scalars(select(ChatSession.sandbox_uid)))
    for _ in range(200):
        candidate = UID_MIN + secrets.randbelow(UID_MAX - UID_MIN + 1)
        if candidate not in used:
            return candidate
    raise RuntimeError("Hết uid cô lập cho phiên làm việc.")


async def create_session(db: AsyncSession, user: User, title: str,
                         ttl_hours: int) -> ChatSession:
    now = utcnow()
    session = ChatSession(
        id=new_id(), owner_id=user.id, title=title[:200] or "Cuộc trò chuyện mới",
        status=STATUS_ACTIVE, sandbox_uid=await next_sandbox_uid(db),
        created_at=now, expires_at=now + timedelta(hours=ttl_hours), last_used_at=now,
    )
    db.add(session)
    await db.commit()
    await audit.record(db, "session_created", user_id=user.id, session_id=session.id,
                       detail={"expires_at": session.expires_at.isoformat()})
    return session


def seconds_left(session: ChatSession, now: datetime | None = None) -> int:
    return max(0, int((session.expires_at - (now or utcnow())).total_seconds()))


async def teardown(db: AsyncSession, sandbox: SandboxClient, session: ChatSession,
                   *, reason: str, user_id: str | None = None,
                   redis: Any = None) -> dict[str, Any]:
    """The mandatory expiry sequence: stop, destroy, erase, invalidate, mark expired."""
    if session.status == STATUS_DELETED:
        return {"session_id": session.id, "already": True}

    session.status = STATUS_CLOSING
    await db.commit()

    destroyed = False
    bytes_freed = 0
    try:
        await sandbox.cancel_running(session.id)
    except SandboxError as exc:
        log.warning("Không huỷ được lệnh đang chạy của phiên %s: %s", session.id, exc)
    try:
        result = await sandbox.destroy(session.id)
        bytes_freed = int(result.get("bytes_freed", 0))
        destroyed = True
    except SandboxError as exc:
        log.error("Không xoá được sandbox của phiên %s: %s", session.id, exc)

    # Chat history, tool transcripts and artifact records are erased with the session.
    await db.execute(delete(ToolRun).where(ToolRun.session_id == session.id))
    await db.execute(delete(Artifact).where(Artifact.session_id == session.id))
    await db.execute(delete(Message).where(Message.session_id == session.id))
    await db.execute(delete(JobRecord).where(JobRecord.session_id == session.id))

    if redis is not None:
        await revoke_download(redis, session.id)

    session.sandbox_id = None
    session.status = STATUS_EXPIRED
    session.closed_at = utcnow()
    await db.commit()

    await audit.record(db, "session_teardown", user_id=user_id, session_id=session.id,
                       detail={"reason": reason, "sandbox_destroyed": destroyed,
                               "bytes_freed": bytes_freed})
    return {"session_id": session.id, "destroyed": destroyed, "bytes_freed": bytes_freed,
            "message": EXPIRED_MESSAGE}


async def expire_due(db: AsyncSession, sandbox: SandboxClient, redis: Any = None,
                     now: datetime | None = None) -> dict[str, int]:
    """Close every session past its fixed expiry. Never extended by activity."""
    now = now or datetime.now(timezone.utc)
    due = list(await db.scalars(
        select(ChatSession).where(ChatSession.expires_at <= now,
                                  ChatSession.status.in_([STATUS_ACTIVE, STATUS_CLOSING]))
    ))
    freed = 0
    destroyed = 0
    for session in due:
        result = await teardown(db, sandbox, session, reason="ttl",
                                user_id=session.owner_id, redis=redis)
        freed += int(result.get("bytes_freed", 0))
        destroyed += 1 if result.get("destroyed") else 0
    return {"sessions_closed": len(due), "sandboxes_destroyed": destroyed, "bytes_freed": freed}


async def revoke_download(redis: Any, session_id: str) -> None:
    """Download links are bound to the session; mark the session revoked on teardown."""
    try:
        await redis.setex(f"revoked_session|{session_id}", REVOKED_SESSION_TTL_S, "1")
    except Exception as exc:  # noqa: BLE001 - the token check fails closed on redis errors
        log.warning("Không thu hồi được liên kết tải của phiên %s: %s", session_id, exc)


async def download_revoked(redis: Any, session_id: str) -> bool:
    try:
        return bool(await redis.exists(f"revoked_session|{session_id}"))
    except Exception:  # noqa: BLE001
        return True


async def collect_orphans(db: AsyncSession, sandbox: SandboxClient) -> dict[str, Any]:
    """Remove sandboxes/workspaces whose session is gone, expired or closed.

    A sandbox that ran a command within ORPHAN_GRACE_S is skipped even when no live
    session claims it: the backend starts the container just before the row that owns
    it becomes visible, so a brand-new sandbox can briefly look orphaned, and collecting
    one mid-command would destroy a live session's work. Idle long enough and it is a
    genuine leftover, so it still gets removed.
    """
    live = set(await db.scalars(
        select(ChatSession.id).where(ChatSession.status == STATUS_ACTIVE,
                                     ChatSession.expires_at > utcnow())
    ))
    try:
        items = await sandbox.orphans(sorted(live))
    except SandboxError as exc:
        return {"error": str(exc), "removed": 0}

    removed = 0
    freed = 0
    waiting = 0
    for item in items:
        session_id = item.get("session_id") or ""
        if not session_id or session_id in live:
            continue
        if float(item.get("idle_s", 0) or 0) < ORPHAN_GRACE_S:
            waiting += 1
            continue
        try:
            result = await sandbox.destroy(session_id)
            freed += int(result.get("bytes_freed", 0))
            removed += 1
        except SandboxError as exc:
            log.warning("Dọn sandbox mồ côi của phiên %s thất bại: %s", session_id, exc)
    return {"removed": removed, "bytes_freed": freed, "seen": len(items), "waiting": waiting}


async def active_count(db: AsyncSession) -> int:
    return int(await db.scalar(
        select(func.count(ChatSession.id)).where(ChatSession.status == STATUS_ACTIVE,
                                                 ChatSession.expires_at > utcnow())
    ) or 0)


async def purge_deleted(db: AsyncSession, older_than_hours: int = 24) -> int:
    """Drop the session row itself once retention has passed."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=older_than_hours)
    stale = list(await db.scalars(
        select(ChatSession).where(ChatSession.status == STATUS_EXPIRED,
                                  ChatSession.closed_at.is_not(None),
                                  ChatSession.closed_at < cutoff)
    ))
    for session in stale:
        session.status = STATUS_DELETED
    await db.commit()
    return len(stale)
