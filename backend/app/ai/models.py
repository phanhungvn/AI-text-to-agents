"""The admin-maintained model catalogue, and how a chat turn picks one of them.

A turn may only ever use a row an admin created: the browser sends a `model_id`, never a
base URL or a key. Values left blank on a row fall back to the global AI configuration,
so switching providers stays a one-row edit instead of an environment deploy.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import config as ai_config
from app.models import AiModel, utcnow

TIERS = ("tiet-kiem", "can-bang", "manh-nhat")
TIER_LABELS = {"tiet-kiem": "Tiết kiệm", "can-bang": "Cân bằng", "manh-nhat": "Mạnh nhất"}

# "tier" is deliberately absent: it is an enumerated value checked below, and listing it
# here would let the text branch claim it first and accept any string.
TEXT_KEYS = ("name", "model", "base_url", "note")


class ModelError(ValueError):
    pass


def _clean_text(key: str, value: Any) -> str:
    if not isinstance(value, str):
        raise ModelError(f"{key} phải là chuỗi.")
    limit = 500 if key == "base_url" else 400
    if len(value) > limit:
        raise ModelError(f"{key} dài tối đa {limit} ký tự.")
    return value.strip()


def clean_patch(values: dict[str, Any]) -> dict[str, Any]:
    """Validate a partial update into the shape stored on the row."""
    out: dict[str, Any] = {}
    for key, value in values.items():
        if value is None:
            continue
        if key in TEXT_KEYS:
            out[key] = _clean_text(key, value)
            if key == "base_url" and out[key]:
                out[key] = ai_config.validate_base_url(out[key])
        elif key == "tier":
            if value not in TIERS:
                raise ModelError(f"Mức độ phải là một trong {', '.join(TIERS)}.")
            out[key] = value
        elif key in ("max_tokens", "temperature", "json_mode"):
            out[key] = ai_config.coerce(f"ai_{key}", value)
        elif key in ("is_default", "is_active"):
            if not isinstance(value, bool):
                raise ModelError(f"{key} phải là đúng/sai.")
            out[key] = value
        elif key == "api_key":
            if not isinstance(value, str) or len(value) > 400:
                raise ModelError("API key không hợp lệ.")
            out[key] = value.strip()
        else:
            raise ModelError(f"Khoá model không hợp lệ: {key}")
    return out


def apply(row: AiModel, patch: dict[str, Any]) -> None:
    for key, value in patch.items():
        setattr(row, key, value)
    row.updated_at = utcnow()


async def ordered(db: AsyncSession, *, active_only: bool = False) -> list[AiModel]:
    clause = select(AiModel)
    if active_only:
        clause = clause.where(AiModel.is_active.is_(True))
    return list(await db.scalars(clause.order_by(AiModel.is_default.desc(), AiModel.name)))


async def resolve(db: AsyncSession, model_id: str = "") -> tuple[dict[str, Any], AiModel | None]:
    """Provider config for this turn plus the row it came from.

    With no usable id the global configuration is used unchanged, so a platform that
    never touched the catalogue behaves exactly as it did before the table existed.
    """
    values = dict(await ai_config.effective(db))
    row: AiModel | None = None
    if model_id:
        row = await db.get(AiModel, model_id)
        if row is not None and not row.is_active:
            row = None
    if row is None and not model_id:
        row = await db.scalar(select(AiModel).where(AiModel.is_active.is_(True),
                                                   AiModel.is_default.is_(True)))
    if row is not None:
        values["ai_model"] = row.model
        if row.base_url:
            values["ai_base_url"] = row.base_url
        if row.api_key:
            values["ai_api_key"] = row.api_key
        values["ai_max_tokens"] = row.max_tokens
        values["ai_temperature"] = row.temperature
        values["ai_json_mode"] = row.json_mode
        values["ai_label"] = row.name
    else:
        values["ai_label"] = values["ai_model"]
    return values, row


def public(row: AiModel) -> dict[str, Any]:
    """Dashboard and picker view. Deliberately no API key."""
    return {
        "id": row.id, "name": row.name, "model": row.model,
        "base_url": row.base_url, "tier": row.tier, "tier_label": TIER_LABELS.get(row.tier, ""),
        "max_tokens": row.max_tokens, "temperature": row.temperature,
        "json_mode": row.json_mode, "is_default": row.is_default, "is_active": row.is_active,
        "note": row.note, "key_present": bool(row.api_key),
        "created_at": row.created_at.isoformat() if isinstance(row.created_at, datetime) else "",
        "updated_at": row.updated_at.isoformat() if isinstance(row.updated_at, datetime) else "",
    }
