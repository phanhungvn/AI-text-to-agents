"""Usage packages and discount codes.

A plan is a set of limits with a price attached; a coupon discounts one plan (or any
plan) by a percentage or a fixed amount of Vietnamese đồng. Nothing here charges money —
there is no payment provider in this platform — so a quote is an honest calculation the
admin can show a customer, and the limits inside a plan are the part the system enforces.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Coupon, Plan, User, new_id, utcnow
from app import quota

PERIODS = ("day", "week", "month", "year")
PERIOD_LABELS = {"day": "Theo ngày", "week": "Theo tuần", "month": "Theo tháng",
                 "year": "Theo năm"}
KINDS = ("percent", "amount")
MAX_PLAN_LIMIT = 200

# Seed packages, created once on an empty table so a fresh install has something to
# assign. Prices are VND; the room count is the one the user asked to raise.
DEFAULT_PLANS: tuple[dict[str, Any], ...] = (
    {"code": "free", "name": "Trải nghiệm", "period": "day", "price": 0,
     "description": "Thử nền tảng: 1 đoạn chat, 1 sandbox, 20 tin nhắn mỗi giờ.",
     "limits": {"max_sessions": 1, "max_concurrent_sandboxes": 1, "messages_per_hour": 20,
                "monthly_tokens": 200_000, "workspace_mb": 256}},
    {"code": "ca-nhan", "name": "Cá nhân", "period": "month", "price": 199_000,
     "description": "5 đoạn chat đồng thời, 2 sandbox, 60 tin nhắn mỗi giờ.",
     "limits": {"max_sessions": 5, "max_concurrent_sandboxes": 2, "messages_per_hour": 60,
                "monthly_tokens": 2_000_000}},
    {"code": "nhom", "name": "Nhóm / Lớp học", "period": "month", "price": 499_000,
     "description": "10 đoạn chat đồng thời, 4 sandbox, 120 tin nhắn mỗi giờ.",
     "limits": {"max_sessions": 10, "max_concurrent_sandboxes": 4, "messages_per_hour": 120,
                "monthly_tokens": 6_000_000}},
    {"code": "nam", "name": "Năm", "period": "year", "price": 3_990_000,
     "description": "Như gói Nhóm, trả theo năm.",
     "limits": {"max_sessions": 10, "max_concurrent_sandboxes": 4, "messages_per_hour": 120,
                "monthly_tokens": 6_000_000}},
)


class BillingError(ValueError):
    def __init__(self, message: str, *, code: str = "invalid", status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _clean_limits(raw: Any) -> dict[str, Any]:
    try:
        return quota.check(raw if isinstance(raw, dict) else {})
    except quota.LimitError as exc:
        raise BillingError(str(exc)) from exc


def clean_plan(values: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {}
    allowed = {"code", "name", "description", "period", "price", "limits", "is_active"}
    for key, value in values.items():
        if key not in allowed:
            raise BillingError(f"Khoá gói không hợp lệ: {key}")
        if value is None and partial:
            continue
        if key in ("code", "name", "description"):
            text = str(value).strip()
            limit = {"code": 48, "name": 120, "description": 1000}[key]
            if len(text) > limit:
                raise BillingError(f"{key} dài tối đa {limit} ký tự.")
            if key in ("code", "name") and not text:
                raise BillingError(f"{key} không được trống.")
            out[key] = text.lower() if key == "code" else text
        elif key == "period":
            if value not in PERIODS:
                raise BillingError(f"Kỳ hạn phải là một trong {', '.join(PERIODS)}.")
            out[key] = value
        elif key == "price":
            if isinstance(value, bool) or not isinstance(value, (int, float)) \
                    or value < 0 or value > 1_000_000_000:
                raise BillingError("Giá phải từ 0 tới 1.000.000.000 đồng.")
            out[key] = int(round(float(value)))
        elif key == "limits":
            out[key] = _clean_limits(value)
        elif key == "is_active":
            if not isinstance(value, bool):
                raise BillingError("is_active phải là đúng/sai.")
            out[key] = value
    if not partial and "code" not in out and "name" not in out:
        raise BillingError("Cần ít nhất mã gói và tên gói.")
    return out


def clean_coupon(values: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {}
    allowed = {"code", "kind", "value", "plan_id", "min_amount", "max_uses",
               "starts_at", "ends_at", "is_active", "note"}
    for key, value in values.items():
        if key not in allowed:
            raise BillingError(f"Khoá mã giảm giá không hợp lệ: {key}")
        if value is None and partial:
            continue
        if key == "code":
            text = str(value).strip().upper()
            if not 3 <= len(text) <= 64:
                raise BillingError("Mã giảm giá cần 3 tới 64 ký tự.")
            out[key] = text
        elif key == "kind":
            if value not in KINDS:
                raise BillingError("Loại giảm giá phải là percent hoặc amount.")
            out[key] = value
        elif key == "value":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                raise BillingError("Giá trị giảm giá phải là số không âm.")
            out[key] = int(round(float(value)))
        elif key in ("min_amount", "max_uses"):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                raise BillingError(f"{key} phải là số không âm.")
            out[key] = int(round(float(value)))
        elif key == "note":
            out[key] = str(value)[:400]
        elif key in ("starts_at", "ends_at"):
            out[key] = _moment(value) if value else None
        elif key == "plan_id":
            out[key] = str(value).strip()[:32] if value else None
        elif key == "is_active":
            if not isinstance(value, bool):
                raise BillingError("is_active phải là đúng/sai.")
            out[key] = value
    if not partial and "code" not in out:
        raise BillingError("Cần mã giảm giá.")
    return out


def _moment(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    text = str(raw).strip()
    for pattern in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(text, pattern)
            return parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    raise BillingError(f"Ngày giờ không hợp lệ: {text[:40]}")


def discount_for(coupon: Coupon, price: int) -> int:
    if coupon.kind == "percent":
        return int(round(price * min(coupon.value, 100) / 100))
    return min(coupon.value, price)


async def quote(db: AsyncSession, plan_code: str, coupon_code: str = "") -> dict[str, Any]:
    """Price for one plan, optionally with one code applied. Reasons come back in
    Vietnamese because the admin pastes them into a chat with a customer."""
    plan = await db.scalar(select(Plan).where(Plan.code == plan_code.lower().strip()))
    if plan is None:
        raise BillingError("Không tìm thấy gói này.", code="plan_not_found", status=404)
    result: dict[str, Any] = {"plan": plan_public(plan), "coupon": None,
                              "discount": 0, "final_price": plan.price, "reason": ""}
    code = coupon_code.strip().upper()
    if not code:
        return result
    coupon = await db.scalar(select(Coupon).where(Coupon.code == code))
    if coupon is None:
        raise BillingError("Mã giảm giá không tồn tại.", code="coupon_not_found", status=404)
    now = utcnow()
    if not coupon.is_active:
        raise BillingError("Mã giảm giá đã tắt.", code="coupon_inactive")
    if coupon.starts_at and coupon.starts_at > now:
        raise BillingError("Mã giảm giá chưa tới hạn sử dụng.", code="coupon_not_started")
    if coupon.ends_at and coupon.ends_at <= now:
        raise BillingError("Mã giảm giá đã hết hạn.", code="coupon_expired")
    if coupon.max_uses and coupon.used_count >= coupon.max_uses:
        raise BillingError("Mã giảm giá đã dùng hết lượt.", code="coupon_used_up")
    if coupon.plan_id and coupon.plan_id != plan.id:
        raise BillingError("Mã giảm giá chỉ áp dụng cho một gói khác.",
                           code="coupon_plan_mismatch")
    if plan.price < coupon.min_amount:
        raise BillingError(f"Gói này chưa đạt mức tối thiểu {coupon.min_amount} đồng.",
                           code="coupon_min_amount")
    result["discount"] = discount_for(coupon, plan.price)
    result["final_price"] = max(0, plan.price - result["discount"])
    result["coupon"] = coupon_public(coupon)
    return result


async def list_plans(db: AsyncSession) -> list[Plan]:
    return list(await db.scalars(select(Plan).order_by(Plan.price, Plan.name)))


async def list_coupons(db: AsyncSession) -> list[Coupon]:
    return list(await db.scalars(select(Coupon).order_by(Coupon.created_at.desc())))


async def counts_by_plan(db: AsyncSession) -> dict[str | None, int]:
    rows = (await db.execute(select(User.plan_id).where(User.plan_id.is_not(None)))).all()
    counts: dict[str | None, int] = {}
    for (plan_id,) in rows:
        counts[plan_id] = counts.get(plan_id, 0) + 1
    return counts


async def seed_default_plans(db: AsyncSession) -> None:
    """Create the starter packages once; never overwrite an admin's edits."""
    if (await db.scalar(select(Plan.id).limit(1))) is not None:
        return
    for item in DEFAULT_PLANS:
        db.add(Plan(id=new_id(), code=item["code"], name=item["name"],
                    description=item["description"], period=item["period"],
                    price=item["price"], limits=item["limits"], is_active=True))
    await db.commit()


def plan_public(row: Plan) -> dict[str, Any]:
    return {"id": row.id, "code": row.code, "name": row.name, "description": row.description,
            "period": row.period, "period_label": PERIOD_LABELS.get(row.period, row.period),
            "price": row.price, "limits": quota.sanitize(row.limits),
            "is_active": row.is_active,
            "created_at": row.created_at.isoformat() if isinstance(row.created_at, datetime) else ""}


def coupon_public(row: Coupon) -> dict[str, Any]:
    def stamp(value: datetime | None) -> str:
        return value.isoformat() if isinstance(value, datetime) else ""

    return {"id": row.id, "code": row.code, "kind": row.kind, "value": row.value,
            "plan_id": row.plan_id, "min_amount": row.min_amount, "max_uses": row.max_uses,
            "used_count": row.used_count, "starts_at": stamp(row.starts_at),
            "ends_at": stamp(row.ends_at), "is_active": row.is_active, "note": row.note,
            "created_at": stamp(row.created_at)}
