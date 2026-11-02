"""Effective AI configuration: environment defaults overridden by admin edits.

The provider is built from this module only, so a chat turn and the admin dashboard
always describe the same configuration. The API key never leaves the server.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import AiConfig

AI_KEYS = ("ai_base_url", "ai_model", "ai_max_tokens", "ai_temperature", "ai_json_mode")

# The AI call is made by this backend process, so an admin could otherwise aim it at a
# cloud metadata endpoint. The local gateway host is intentional; metadata is not.
BLOCKED_HOSTS = {"169.254.169.254", "metadata.google.internal", "metadata"}

# "Test connection" runs in front of a person waiting, so it gets its own wall-clock
# budget instead of AI_TIMEOUT — a provider call retries three times, and 3 × 120 s would
# hold an admin request (and its database connection) open for six minutes.
PROBE_DEADLINE_S = 25.0
PROBE_TIMEOUT_MESSAGE = (
    f"Model không trả lời trong {int(PROBE_DEADLINE_S)} giây. Kiểm tra lại AI_BASE_URL, "
    "AI_MODEL và khoá API — tên model không tồn tại thường bị cổng gateway giữ mở."
)


class ConfigError(ValueError):
    pass


def validate_base_url(raw: object) -> str:
    if not isinstance(raw, str):
        raise ConfigError("Đường dẫn AI phải là chuỗi.")
    value = raw.strip()
    if not value or len(value) > 500 or any(ord(c) < 32 or c.isspace() for c in value):
        raise ConfigError("Đường dẫn AI rỗng, quá dài hoặc chứa ký tự không hợp lệ.")
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https"):
        raise ConfigError("Đường dẫn AI phải bắt đầu bằng http:// hoặc https://.")
    if not parts.netloc or parts.username or parts.password:
        raise ConfigError("Đường dẫn AI không được chứa tài khoản đăng nhập.")
    if parts.hostname and parts.hostname.lower() in BLOCKED_HOSTS:
        raise ConfigError("Đường dẫn AI trỏ tới địa chỉ metadata, không được phép.")
    if parts.query or parts.fragment:
        raise ConfigError("Đường dẫn AI không được chứa truy vấn hoặc fragment.")
    return value.rstrip("/")


def coerce(key: str, value: Any) -> Any:
    if key == "ai_base_url":
        return validate_base_url(value)
    if key == "ai_model":
        if not isinstance(value, str) or not value.strip() or len(value) > 160:
            raise ConfigError("Tên model không hợp lệ.")
        return value.strip()
    if key == "ai_max_tokens":
        if not isinstance(value, int) or isinstance(value, bool) or not 256 <= value <= 32_000:
            raise ConfigError("ai_max_tokens phải là số nguyên từ 256 tới 32000.")
        return value
    if key == "ai_temperature":
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= float(value) <= 2:
            raise ConfigError("ai_temperature phải trong khoảng 0 tới 2.")
        return float(value)
    if key == "ai_json_mode":
        if not isinstance(value, bool):
            raise ConfigError("ai_json_mode phải là đúng/sai.")
        return value
    raise ConfigError(f"Khoá AI không biết: {key}")


def env_defaults() -> dict[str, Any]:
    return {
        "ai_base_url": settings.ai_base_url,
        "ai_model": settings.ai_model,
        "ai_max_tokens": settings.ai_max_tokens,
        "ai_temperature": settings.ai_temperature,
        "ai_json_mode": bool(settings.ai_json_mode),
    }


def merge(row: AiConfig | None) -> dict[str, Any]:
    stored = row.values if row and isinstance(row.values, dict) else {}
    values = env_defaults()
    for key in AI_KEYS:
        if key in stored and stored[key] not in (None, ""):
            values[key] = stored[key]
    return values


async def load(db: AsyncSession) -> tuple[AiConfig | None, dict[str, Any]]:
    """Row plus the values the dashboard shows, secret included."""
    row = await db.scalar(select(AiConfig).where(AiConfig.id == 1))
    values = merge(row)
    values["ai_api_key"] = (row.api_key if row and row.api_key else settings.ai_api_key)
    return row, values


async def effective(db: AsyncSession) -> dict[str, Any]:
    """Everything the provider needs, with the secret resolved last."""
    _, values = await load(db)
    values["ai_timeout"] = settings.ai_timeout
    return values


def public(row: AiConfig | None, values: dict[str, Any]) -> dict[str, Any]:
    """Dashboard view. Deliberately no API key — only whether one is set."""
    key_source = "db" if row and row.api_key else ("env" if settings.ai_api_key else "")
    return {
        "base_url": values["ai_base_url"],
        "model": values["ai_model"],
        "max_tokens": values["ai_max_tokens"],
        "temperature": values["ai_temperature"],
        "json_mode": values["ai_json_mode"],
        "configured": bool(values["ai_base_url"] and values["ai_api_key"]),
        "key_present": bool(values["ai_api_key"]),
        "key_source": key_source,
        "env_base_url": settings.ai_base_url,
        "env_model": settings.ai_model,
        "overridden": sorted(k for k in AI_KEYS if row and isinstance(row.values, dict)
                             and row.values.get(k) not in (None, "")),
        "updated_at": row.updated_at.isoformat() if row and isinstance(row.updated_at, datetime) else "",
    }
