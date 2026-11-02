"""Public site copy: header, footer and the announcement banner.

One row, edited by an admin, read by anyone — the values are the only text the browser
gets from this module, so every field is length-bounded and every link is checked before
it is stored. A `javascript:` URL saved here would run in every visitor's page.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SiteSetting

MAX_LINKS = 8
MAX_FIELD = 600
LEVELS = ("info", "warning", "success")

DEFAULTS: dict[str, Any] = {
    "site_title": "Agent Studio",
    "site_tagline": "Trợ lý AI làm việc trong môi trường tách biệt",
    "announcement_enabled": False,
    "announcement_text": "",
    "announcement_level": "info",
    "announcement_dismiss_hours": 24,
    "footer_text": "Mọi phiên làm việc tự xoá sau 24 giờ.",
    "footer_links": [],
    "support_email": "",
    "theme_default": "system",
}

# What an anonymous visitor may see. Nothing here is admin-only, but nothing secret
# is stored in this table either.
PUBLIC_KEYS = tuple(DEFAULTS)


class SiteError(ValueError):
    pass


def _clean_link(item: Any) -> dict[str, str]:
    if not isinstance(item, dict):
        raise SiteError("Liên kết ở chân trang phải có nhãn và đường dẫn.")
    label = str(item.get("label", "")).strip()[:60]
    href = str(item.get("href", "")).strip()[:300]
    if not label or not href:
        raise SiteError("Liên kết ở chân trang thiếu nhãn hoặc đường dẫn.")
    if href.startswith(("//", "/\\")):
        # Browsers read "//example.com" and "/\example.com" as off-site even though both
        # start with the "/" that marks an internal link, so they never reach the store.
        raise SiteError(f"Đường dẫn nội bộ không được bắt đầu bằng //: {href[:80]}")
    if not href.startswith(("https://", "mailto:", "/")):
        raise SiteError(f"Đường dẫn không hợp lệ: {href[:80]}")
    return {"label": label, "href": href}


def clean_patch(values: dict[str, Any]) -> dict[str, Any]:
    """Validate a partial update; returns only the keys that changed."""
    out: dict[str, Any] = {}
    for key, value in values.items():
        if key not in DEFAULTS:
            raise SiteError(f"Khoá cài đặt không hợp lệ: {key}")
        if key == "footer_links":
            if not isinstance(value, list) or len(value) > MAX_LINKS:
                raise SiteError(f"Danh sách liên kết tối đa {MAX_LINKS} phần tử.")
            out[key] = [_clean_link(item) for item in value]
        elif key in ("announcement_enabled",):
            if not isinstance(value, bool):
                raise SiteError("Trạng thái thông báo phải là đúng/sai.")
            out[key] = value
        elif key == "announcement_level":
            if value not in LEVELS:
                raise SiteError("Mức thông báo phải là info, warning hoặc success.")
            out[key] = value
        elif key == "announcement_dismiss_hours":
            if isinstance(value, bool) or not isinstance(value, (int, float)) \
                    or not 1 <= int(value) <= 720:
                raise SiteError("Số giờ ẩn thông báo phải từ 1 tới 720.")
            out[key] = int(value)
        elif key == "theme_default":
            if value not in ("light", "dark", "system"):
                raise SiteError("Chủ đề mặc định không hợp lệ.")
            out[key] = value
        else:
            if not isinstance(value, str):
                raise SiteError(f"{key} phải là chuỗi.")
            if len(value) > MAX_FIELD:
                raise SiteError(f"{key} dài tối đa {MAX_FIELD} ký tự.")
            if key == "support_email" and value and "@" not in value:
                raise SiteError("Email hỗ trợ không hợp lệ.")
            out[key] = value.strip() if key == "support_email" else value
    return out


def merged(stored: Any) -> dict[str, Any]:
    values = dict(DEFAULTS)
    if isinstance(stored, dict):
        for key in PUBLIC_KEYS:
            if key in stored and stored[key] is not None:
                values[key] = stored[key]
    if values["announcement_enabled"] and not str(values["announcement_text"]).strip():
        values["announcement_enabled"] = False
    return values


async def load(db: AsyncSession) -> tuple[SiteSetting | None, dict[str, Any]]:
    row = await db.scalar(select(SiteSetting).where(SiteSetting.id == 1))
    return row, merged(row.values if row else None)


async def effective(db: AsyncSession) -> dict[str, Any]:
    _, values = await load(db)
    return values


def public(row: SiteSetting | None, values: dict[str, Any]) -> dict[str, Any]:
    return {
        **{key: values[key] for key in PUBLIC_KEYS},
        "updated_at": row.updated_at.isoformat() if row and isinstance(row.updated_at, datetime)
        else "",
    }
