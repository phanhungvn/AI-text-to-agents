"""Background lifecycle worker.

Runs the mandatory TTL sweep (every 30s, well under the required one minute),
removes orphaned sandboxes left by a crash or a restart, cancels queued jobs whose
session is gone, and trims operational logs.
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal
from datetime import timedelta

import redis.asyncio as aioredis
import httpx
from sqlalchemy import delete, select

from app import logs as app_logs
from app.config import settings
from app.db import SessionLocal
from app.models import AuditEvent, ChatSession, CleanupRun, JobRecord, ToolRun, utcnow
from app.sandbox.client import SandboxClient
from app.sessions import lifecycle

log = logging.getLogger("agentstudio.worker")

SWEEP_INTERVAL_S = int(os.environ.get("SWEEP_INTERVAL_S", "30"))
ORPHAN_INTERVAL_S = int(os.environ.get("ORPHAN_INTERVAL_S", "60"))
RETENTION_DAYS = int(os.environ.get("AUDIT_RETENTION_DAYS", "30"))

_stop = asyncio.Event()


async def sweep_once(sandbox: SandboxClient, redis) -> dict[str, int]:
    async with SessionLocal() as db:
        result = await lifecycle.expire_due(db, sandbox, redis=redis)
        if result["sessions_closed"]:
            db.add(CleanupRun(
                sessions_closed=result["sessions_closed"],
                sandboxes_destroyed=result["sandboxes_destroyed"],
                bytes_freed=result["bytes_freed"],
            ))
            await db.commit()

        # A job whose session vanished or expired must never run later.
        stale_jobs = list(await db.scalars(
            select(JobRecord).where(JobRecord.status == "queued")
        ))
        live_ids = set(await db.scalars(
            select(ChatSession.id).where(ChatSession.status == "ACTIVE")
        ))
        cancelled = 0
        for job in stale_jobs:
            if job.session_id not in live_ids or job.expires_at <= utcnow():
                job.status = "cancelled"
                cancelled += 1
        if cancelled:
            await db.commit()

        await redis.set("cleanup:heartbeat", str(utcnow().timestamp()), ex=180)
        return {**result, "jobs_cancelled": cancelled}


async def gc_orphans(sandbox: SandboxClient, redis) -> dict[str, int]:
    async with SessionLocal() as db:
        report = await lifecycle.collect_orphans(db, sandbox)
        if report.get("removed"):
            db.add(CleanupRun(sessions_closed=0, sandboxes_destroyed=report["removed"],
                              bytes_freed=report.get("bytes_freed", 0)))
            await redis.incrby("gc:removed", report["removed"])
            await audit_log(db, report)
        await db.commit()
        return report


async def audit_log(db, report: dict) -> None:
    from app.security import audit

    await audit.record(db, "orphan_gc", detail={"removed": report.get("removed", 0),
                                                "bytes_freed": report.get("bytes_freed", 0)})


async def trim_logs() -> int:
    """Keep only the operational history the retention policy allows."""
    cutoff = utcnow() - timedelta(days=RETENTION_DAYS)
    async with SessionLocal() as db:
        events = await db.execute(delete(AuditEvent).where(AuditEvent.created_at < cutoff))
        runs = await db.execute(delete(ToolRun).where(ToolRun.created_at < cutoff))
        old = await db.execute(delete(CleanupRun).where(CleanupRun.created_at < cutoff))
        await db.commit()
        return (events.rowcount or 0) + (runs.rowcount or 0) + (old.rowcount or 0)


async def main() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s agentstudio.worker %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    # The worker's own lines belong in the admin log terminal too; it is the process that
    # actually destroys expired sessions, so "did the 24 h promise hold?" is answered here.
    app_logs.install("worker")
    pump = asyncio.create_task(app_logs.pump(redis))
    http = httpx.AsyncClient(timeout=60)
    sandbox = SandboxClient(settings.sandbox_manager_url, settings.sandbox_manager_token, http)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, _stop.set)

    log.info("Worker bắt đầu: quét TTL mỗi %ss, dọn sandbox mồ côi mỗi %ss, runtime=%s",
             SWEEP_INTERVAL_S, ORPHAN_INTERVAL_S, settings.sandbox_runtime)

    # First action after a restart: clean up whatever a crash or a reboot orphaned.
    try:
        gc_report = await gc_orphans(sandbox, redis)
        log.info("Dọn sandbox mồ côi lúc khởi động: %s", gc_report)
    except Exception as exc:  # noqa: BLE001
        log.warning("Dọn sandbox mồ côi lúc khởi động thất bại: %s", type(exc).__name__)

    sweeps = 0
    while not _stop.is_set():
        try:
            await sweep_once(sandbox, redis)
        except Exception as exc:  # noqa: BLE001
            log.exception("Quét TTL thất bại: %s", exc)
        sweeps += 1
        if sweeps % max(1, ORPHAN_INTERVAL_S // SWEEP_INTERVAL_S) == 0:
            try:
                await gc_orphans(sandbox, redis)
            except Exception as exc:  # noqa: BLE001
                log.warning("Dọn sandbox mồ côi thất bại: %s", exc)
        if sweeps % 360 == 0:
            try:
                removed = await trim_logs()
                if removed:
                    log.info("Đã xoá %s dòng nhật ký cũ", removed)
            except Exception as exc:  # noqa: BLE001
                log.warning("Xoá nhật ký cũ thất bại: %s", exc)
        try:
            await asyncio.wait_for(_stop.wait(), timeout=SWEEP_INTERVAL_S)
        except asyncio.TimeoutError:
            continue

    pump.cancel()
    await http.aclose()
    await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
