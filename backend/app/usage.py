"""Token accounting per AI call.

The provider's own `usage` block is used when it exists; otherwise the number is a
character estimate stored with `estimated = true`. Budgets are compared against these
rows, and the dashboard shows which figure is measured and which is estimated — an
estimate is never presented as a billed number.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.provider import Completion
from app.models import UsageEvent, utcnow


async def record(db: AsyncSession, *, user_id: str | None, session_id: str | None,
                 completion: Completion) -> None:
    if not completion.total_tokens:
        return
    db.add(UsageEvent(user_id=user_id, session_id=session_id, model=completion.model[:160],
                      prompt_tokens=completion.prompt_tokens,
                      completion_tokens=completion.completion_tokens,
                      estimated=completion.estimated, created_at=utcnow()))
    await db.commit()


def month_start(now: datetime | None = None) -> datetime:
    moment = now or datetime.now(timezone.utc)
    start = moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return start if start.tzinfo else start.replace(tzinfo=timezone.utc)


def _totals(*conditions: Any) -> Any:
    """One row of (prompt, completion, calls, estimated_calls) for a set of filters."""
    return select(
        func.coalesce(func.sum(UsageEvent.prompt_tokens), 0),
        func.coalesce(func.sum(UsageEvent.completion_tokens), 0),
        func.count(UsageEvent.id),
        func.coalesce(func.sum(case((UsageEvent.estimated.is_(True), 1), else_=0)), 0),
    ).where(*conditions)


async def tokens_since(db: AsyncSession, user_id: str, since: datetime) -> int:
    prompt, done, _, _ = (await db.execute(
        _totals(UsageEvent.user_id == user_id, UsageEvent.created_at >= since))).one()
    return int(prompt) + int(done)


async def month_usage(db: AsyncSession, user_id: str) -> dict[str, Any]:
    since = month_start()
    prompt, done, calls, estimates = (await db.execute(
        _totals(UsageEvent.user_id == user_id, UsageEvent.created_at >= since))).one()
    return {"total": int(prompt) + int(done), "prompt_tokens": int(prompt),
            "completion_tokens": int(done), "calls": int(calls),
            "estimated_calls": int(estimates), "since": since.isoformat()}


async def month_usage_by_users(db: AsyncSession, user_ids: list[str]) -> dict[str, int]:
    """Bulk variant for the users table, so the dashboard needs one query, not N."""
    if not user_ids:
        return {}
    rows = (await db.execute(
        select(
            UsageEvent.user_id,
            func.coalesce(func.sum(UsageEvent.prompt_tokens), 0),
            func.coalesce(func.sum(UsageEvent.completion_tokens), 0),
        ).where(UsageEvent.user_id.in_(user_ids),
                UsageEvent.created_at >= month_start())
        .group_by(UsageEvent.user_id)
    )).all()
    return {str(user_id): int(prompt) + int(done) for user_id, prompt, done in rows}
