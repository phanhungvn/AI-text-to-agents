"""Recent log lines, mirrored into Redis so the admin terminal can read them.

Only this application's own logging is captured. Nothing here opens the Docker socket or
tails host log files: an admin page that could do that would also be a window into every
other project on the machine, and the lines it would show are English access logs nobody
asked for.
"""
from __future__ import annotations

import asyncio
import collections
import json
import logging
from datetime import datetime, timezone
from typing import Any

STREAM = "logs:stream"
CHANNEL = "logs:live"
KEEP = 500
FLUSH_INTERVAL_S = 1.0
MAX_MESSAGE = 400

_buffer: collections.deque[str] = collections.deque(maxlen=2000)
LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


class MemoryHandler(logging.Handler):
    """Turns a record into a JSON line and buffers it; never touches the network."""

    def __init__(self, proc: str) -> None:
        super().__init__()
        self._proc = proc[:16]

    def emit(self, record: logging.LogRecord) -> None:
        try:
            _buffer.append(json.dumps({
                "t": datetime.fromtimestamp(record.created, timezone.utc)
                .isoformat(timespec="seconds"),
                "lv": record.levelname,
                "proc": self._proc,
                "src": record.name.removeprefix("agentstudio").strip(":.") or "app",
                "msg": self.format(record)[:MAX_MESSAGE],
            }, ensure_ascii=False))
        except Exception:  # noqa: BLE001 - a raising log handler recurses into logging
            pass


def install(proc: str, level: int = logging.INFO) -> None:
    handler = MemoryHandler(proc)
    handler.setLevel(level)
    handler.setFormatter(logging.Formatter("%(message)s"))
    root = logging.getLogger("agentstudio")
    root.addHandler(handler)
    if root.level == logging.NOTSET or root.level > level:
        root.setLevel(level)


def drain() -> list[str]:
    lines = list(_buffer)
    _buffer.clear()
    return lines


async def pump(redis: Any) -> None:
    """Background task: append buffered lines to the ring and wake open terminals."""
    while True:
        await asyncio.sleep(FLUSH_INTERVAL_S)
        lines = drain()
        if not lines:
            continue
        try:
            pipe = redis.pipeline()
            for line in lines:
                pipe.rpush(STREAM, line)
                pipe.publish(CHANNEL, line)
            pipe.ltrim(STREAM, -KEEP, -1)
            await pipe.execute()
        except Exception:  # noqa: BLE001 - redis down: keep buffering, retry next tick
            continue


async def tail(redis: Any, limit: int = 200, level: str = "") -> list[dict[str, Any]]:
    """Last `limit` lines, oldest first — the shape a terminal renders top to bottom."""
    limit = max(1, min(limit, KEEP))
    raw: list[str] = []
    try:
        raw = list(await redis.lrange(STREAM, -limit * 4, -1))
    except Exception:  # noqa: BLE001 - fall back to this process's own buffer
        raw = list(_buffer)[-limit:]
    out: list[dict[str, Any]] = []
    for item in raw:
        try:
            entry = json.loads(item)
        except (TypeError, ValueError):
            continue
        if level and entry.get("lv") != level:
            continue
        out.append(entry)
    return out[-limit:]


def line(entry: dict[str, Any]) -> str:
    """Plain-text form for a terminal view: 2026-11-02T09:12:03+00:00 INFO backend msg."""
    return (f"{entry.get('t', '')} {str(entry.get('lv', ''))[:8]:<8} "
            f"{entry.get('proc', ''):<8} {entry.get('msg', '')}")
