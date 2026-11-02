"""Tunable limits: one list of keys, one list of ranges, one layering rule.

Layers, weakest to strongest: environment defaults, the global row an admin edits in
the dashboard, the user's plan, and finally that user's own quota. A value outside its
range is dropped instead of clamped — silently turning a saved 300 GB into 20 GB would
make the dashboard lie about what it stored.
"""
from __future__ import annotations

from typing import Any

from app.config import settings

# Enforced by the sandbox (memory, cpu, …) — these reach the Sandbox Manager.
SANDBOX_KEYS = ("memory_mb", "cpu", "pids", "workspace_mb", "command_timeout_s",
                "max_agent_steps", "max_concurrent_sandboxes", "max_upload_mb",
                "session_ttl_hours")
# Enforced by the API (how many rooms, how many messages, how much token budget).
ACCOUNT_KEYS = ("max_sessions", "messages_per_hour", "monthly_tokens")
ALL_KEYS = SANDBOX_KEYS + ACCOUNT_KEYS

FLOAT_KEYS = {"cpu"}
# (min, max) in the unit the key name says. 1024 MB is the runtime floor: gVisor itself
# needs room and numpy/matplotlib reserve close to 600 MB of address space.
RANGES: dict[str, tuple[float, float]] = {
    "memory_mb": (1024, 8192),
    "cpu": (0.1, 8),
    "pids": (8, 512),
    "workspace_mb": (32, 20480),
    "command_timeout_s": (5, 300),
    "max_agent_steps": (1, 40),
    "max_concurrent_sandboxes": (1, 12),
    "max_upload_mb": (1, 200),
    "session_ttl_hours": (1, 168),
    "max_sessions": (1, 100),
    "messages_per_hour": (1, 1000),
    "monthly_tokens": (1_000, 100_000_000),
}

UNITS: dict[str, str] = {"memory_mb": "MB", "workspace_mb": "MB", "max_upload_mb": "MB",
                         "cpu": "lõi", "command_timeout_s": "giây", "session_ttl_hours": "giờ",
                         "monthly_tokens": "token/tháng"}

LABELS: dict[str, str] = {
    "memory_mb": "RAM mỗi phiên",
    "cpu": "Số lõi CPU",
    "pids": "Số tiến trình",
    "workspace_mb": "Dung lượng bộ nhớ làm việc",
    "command_timeout_s": "Thời gian tối đa một lệnh",
    "max_agent_steps": "Số bước agent mỗi lượt",
    "max_concurrent_sandboxes": "Sandbox chạy đồng thời",
    "max_upload_mb": "Kích thước tệp tải lên",
    "session_ttl_hours": "Tuổi thọ một phiên",
    "max_sessions": "Số đoạn chat đồng thời",
    "messages_per_hour": "Tin nhắn mỗi giờ",
    "monthly_tokens": "Ngân sách token mỗi tháng",
}


class LimitError(ValueError):
    pass


def defaults() -> dict[str, Any]:
    return {
        "memory_mb": settings.memory_mb,
        "cpu": settings.cpu_limit,
        "pids": settings.pids_limit,
        "workspace_mb": settings.workspace_mb,
        "command_timeout_s": settings.command_timeout_s,
        "max_agent_steps": settings.max_agent_steps,
        "max_concurrent_sandboxes": settings.max_concurrent_sandboxes,
        "max_upload_mb": settings.max_upload_mb,
        "session_ttl_hours": settings.session_ttl_hours,
        "max_sessions": settings.max_sessions,
        "messages_per_hour": settings.messages_per_hour,
        "monthly_tokens": settings.monthly_tokens,
    }


def _number(key: str, value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    low, high = RANGES[key]
    if not low <= float(value) <= high:
        return None
    return float(value) if key in FLOAT_KEYS else int(round(float(value)))


def check(values: dict[str, Any]) -> dict[str, Any]:
    """Validate a whole layer. Raises on the first bad key; returns the clean dict."""
    cleaned: dict[str, Any] = {}
    for key, value in values.items():
        if key not in ALL_KEYS:
            raise LimitError(f"Khoá giới hạn không hợp lệ: {key}")
        if value is None:
            continue
        number = _number(key, value)
        if number is None:
            low, high = RANGES[key]
            raise LimitError(f"{LABELS[key]} phải trong khoảng {low} tới {high}.")
        cleaned[key] = number
    return cleaned


def sanitize(values: Any) -> dict[str, Any]:
    """Same rules, but silently drops anything unusable.

    Used when merging stored data: a row written by an older version, or a key taken
    out of the range table later, must not break every chat turn.
    """
    if not isinstance(values, dict):
        return {}
    out: dict[str, Any] = {}
    for key, value in values.items():
        if key in ALL_KEYS and value is not None:
            number = _number(key, value)
            if number is not None:
                out[key] = number
    return out


def overlay(base: dict[str, Any], extra: Any, only: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Merge one layer over another, optionally restricted to a set of keys."""
    cleaned = sanitize(extra)
    if only is not None:
        cleaned = {k: v for k, v in cleaned.items() if k in only}
    return {**base, **cleaned}


def describe(key: str, value: Any) -> str:
    unit = UNITS.get(key, "")
    return f"{value}{(' ' + unit) if unit else ''}"
