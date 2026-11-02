"""Admin CRUD for the commercial surface: packages, discount codes, public copy and
the model catalogue.

Same rule as the rest of the admin API: these endpoints change platform records only.
A model row's API key is write-only — stored server-side, never returned — and a plan
can only set limits the platform already knows how to enforce.
"""
from __future__ import annotations

import asyncio
import time
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app import billing, quota, site
from app.ai import config as ai_config
from app.ai import models as model_catalog
from app.ai.provider import AIError, AIProvider
from app.models import AiModel, Coupon, Plan, SiteSetting, User, new_id, utcnow
from app.security import audit
from app.security.deps import DB, csrf_protect, current_user, get_http, require_admin
from app.tools.executor import clean_text

admin_router = APIRouter(prefix="/api/admin", tags=["admin-catalog"])
public_router = APIRouter(prefix="/api/site", tags=["site"])
user_router = APIRouter(prefix="/api/models", tags=["models"])

Admin = Annotated[User, Depends(require_admin)]


def _billing_error(exc: billing.BillingError, fallback: str) -> HTTPException:
    """Name a rejected write, so the dashboard can branch without parsing prose.

    quote() already raises situation-specific codes (coupon_expired, plan_not_found) and
    keeps them; only the bare "invalid" that the field validators raise gets the
    endpoint's own name — the same shape bad_site_value and bad_model_value already use.
    """
    return HTTPException(status_code=exc.status, detail={
        "code": fallback if exc.code == "invalid" else exc.code, "message": str(exc)})


# -------------------------------------------------------------------------- plans
@admin_router.get("/plans")
async def list_plans(admin: Admin, db: DB) -> dict[str, Any]:
    rows = await billing.list_plans(db)
    counts = await billing.counts_by_plan(db)
    return {
        "plans": [{**billing.plan_public(row), "users": counts.get(row.id, 0)} for row in rows],
        "periods": [{"value": key, "label": label} for key, label in billing.PERIOD_LABELS.items()],
        "limit_schema": [{"key": key, "label": quota.LABELS[key], "min": quota.RANGES[key][0],
                          "max": quota.RANGES[key][1], "sandbox": key in quota.SANDBOX_KEYS,
                          "unit": quota.UNITS.get(key, "")} for key in quota.ALL_KEYS],
    }


@admin_router.post("/plans", status_code=201)
async def create_plan(body: dict[str, Any], request: Request, admin: Admin, db: DB,
                      user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    try:
        values = billing.clean_plan(body)
    except billing.BillingError as exc:
        raise _billing_error(exc, "bad_plan_value") from exc
    if await db.scalar(select(Plan).where(Plan.code == values["code"])):
        raise HTTPException(status_code=409, detail={"code": "plan_exists",
                                                    "message": "Mã gói này đã tồn tại."})
    created = Plan(id=new_id(), code=values["code"], name=values.get("name", values["code"]),
                   description=values.get("description", ""), period=values.get("period", "month"),
                   price=values.get("price", 0), limits=values.get("limits", {}),
                   is_active=values.get("is_active", True))
    db.add(created)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail={"code": "plan_exists",
                                                    "message": "Mã gói này đã tồn tại."}) from exc
    await audit.record(db, "admin_plan_created", user_id=admin.id, ip=audit.client_ip(request),
                       detail={"code": created.code, "price": created.price})
    return {"plan": billing.plan_public(created)}


@admin_router.put("/plans/{plan_id}")
async def update_plan(plan_id: str, body: dict[str, Any], request: Request, admin: Admin,
                      db: DB, user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    row = await db.get(Plan, plan_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                    "message": "Không tìm thấy gói này."})
    try:
        values = billing.clean_plan(body, partial=True)
    except billing.BillingError as exc:
        raise _billing_error(exc, "bad_plan_value") from exc
    if "code" in values and values["code"] != row.code:
        if await db.scalar(select(Plan).where(Plan.code == values["code"])):
            raise HTTPException(status_code=409, detail={"code": "plan_exists",
                                                        "message": "Mã gói này đã tồn tại."})
    for key, value in values.items():
        setattr(row, key, value)
    await db.commit()
    await audit.record(db, "admin_plan_updated", user_id=admin.id, ip=audit.client_ip(request),
                       detail={"plan": row.id, "fields": sorted(values)})
    return {"ok": True, "plan": billing.plan_public(row)}


@admin_router.delete("/plans/{plan_id}")
async def delete_plan(plan_id: str, request: Request, admin: Admin, db: DB,
                      user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    row = await db.get(Plan, plan_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                    "message": "Không tìm thấy gói này."})
    members = int(await db.scalar(
        select(func.count(User.id)).where(User.plan_id == plan_id)) or 0)
    if members:
        raise HTTPException(status_code=409, detail={
            "code": "plan_in_use", "users": members,
            "message": f"Còn {members} người dùng đang dùng gói này. Hãy chuyển họ sang gói khác trước."})
    await db.delete(row)
    await db.commit()
    await audit.record(db, "admin_plan_deleted", user_id=admin.id, ip=audit.client_ip(request),
                       detail={"code": row.code})
    return {"ok": True}


# ------------------------------------------------------------------------- coupons
@admin_router.get("/coupons")
async def list_coupons(admin: Admin, db: DB) -> dict[str, Any]:
    rows = await billing.list_coupons(db)
    plans = await billing.list_plans(db)
    return {"coupons": [{**billing.coupon_public(row),
                         "plan_code": _plan_code(plans, row.plan_id)} for row in rows],
            "plans": [{"id": p.id, "code": p.code, "name": p.name, "price": p.price} for p in plans],
            "kinds": billing.KINDS}


@admin_router.post("/coupons", status_code=201)
async def create_coupon(body: dict[str, Any], request: Request, admin: Admin, db: DB,
                        user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    try:
        values = billing.clean_coupon(body)
    except billing.BillingError as exc:
        raise _billing_error(exc, "bad_coupon_value") from exc
    if await db.scalar(select(Coupon).where(Coupon.code == values["code"])):
        raise HTTPException(status_code=409, detail={"code": "coupon_exists",
                                                    "message": "Mã giảm giá này đã tồn tại."})
    plan_id = values.get("plan_id")
    if plan_id and await db.get(Plan, plan_id) is None:
        raise HTTPException(status_code=404, detail={"code": "plan_not_found",
                                                    "message": "Không tìm thấy gói áp dụng."})
    created = Coupon(id=new_id(), code=values["code"], kind=values.get("kind", "percent"),
                     value=values.get("value", 0), plan_id=plan_id,
                     min_amount=values.get("min_amount", 0), max_uses=values.get("max_uses", 0),
                     starts_at=values.get("starts_at"), ends_at=values.get("ends_at"),
                     is_active=values.get("is_active", True), note=values.get("note", ""))
    db.add(created)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail={"code": "coupon_exists",
                                                    "message": "Mã giảm giá này đã tồn tại."}) from exc
    await audit.record(db, "admin_coupon_created", user_id=admin.id, ip=audit.client_ip(request),
                       detail={"code": created.code, "kind": created.kind, "value": created.value})
    return {"coupon": billing.coupon_public(created)}


@admin_router.put("/coupons/{coupon_id}")
async def update_coupon(coupon_id: str, body: dict[str, Any], request: Request, admin: Admin,
                        db: DB, user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    row = await db.get(Coupon, coupon_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                    "message": "Không tìm thấy mã giảm giá."})
    try:
        values = billing.clean_coupon(body, partial=True)
    except billing.BillingError as exc:
        raise _billing_error(exc, "bad_coupon_value") from exc
    if "plan_id" in values and values["plan_id"] and await db.get(Plan, values["plan_id"]) is None:
        raise HTTPException(status_code=404, detail={"code": "plan_not_found",
                                                    "message": "Không tìm thấy gói áp dụng."})
    for key, value in values.items():
        setattr(row, key, value)
    await db.commit()
    await audit.record(db, "admin_coupon_updated", user_id=admin.id, ip=audit.client_ip(request),
                       detail={"coupon": row.id, "fields": sorted(values)})
    return {"ok": True, "coupon": billing.coupon_public(row)}


@admin_router.delete("/coupons/{coupon_id}")
async def delete_coupon(coupon_id: str, request: Request, admin: Admin, db: DB,
                        user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    row = await db.get(Coupon, coupon_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                    "message": "Không tìm thấy mã giảm giá."})
    code = row.code
    await db.delete(row)
    await db.commit()
    await audit.record(db, "admin_coupon_deleted", user_id=admin.id, ip=audit.client_ip(request),
                       detail={"code": code})
    return {"ok": True}


@admin_router.post("/coupons/quote")
async def quote_coupon(body: dict[str, Any], admin: Admin, db: DB) -> dict[str, Any]:
    """What one plan costs with one code applied — the check an admin does before
    sending a customer a price."""
    try:
        return await billing.quote(db, str(body.get("plan_code", "")),
                                  str(body.get("coupon_code", "")))
    except billing.BillingError as exc:
        raise HTTPException(status_code=exc.status, detail={"code": exc.code,
                                                            "message": str(exc)}) from exc


# -------------------------------------------------------------------- site settings
@admin_router.get("/site")
async def get_site(admin: Admin, db: DB) -> dict[str, Any]:
    row, values = await site.load(db)
    return {"site": site.public(row, values)}


@admin_router.put("/site")
async def put_site(body: dict[str, Any], request: Request, admin: Admin, db: DB,
                   user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    try:
        values = site.clean_patch(body)
    except site.SiteError as exc:
        raise HTTPException(status_code=400, detail={"code": "bad_site_value",
                                                    "message": str(exc)}) from exc
    if not values:
        raise HTTPException(status_code=400, detail={"code": "bad_site_value",
                                                    "message": "Không có cài đặt nào để lưu."})
    row = await db.get(SiteSetting, 1)
    if row is None:
        row = SiteSetting(id=1, values={})
        db.add(row)
    row.values = {**(row.values or {}), **values}
    row.updated_at = utcnow()
    await db.commit()
    await audit.record(db, "admin_site_updated", user_id=admin.id, ip=audit.client_ip(request),
                       detail={"fields": sorted(values)})
    fresh, merged = await site.load(db)
    return {"ok": True, "site": site.public(fresh, merged)}


@public_router.get("")
async def public_site(db: DB) -> dict[str, Any]:
    """Header, footer and the announcement banner. No login: a visitor sees them first."""
    row, values = await site.load(db)
    return site.public(row, values)


# ------------------------------------------------------------------ model catalogue
@admin_router.get("/models")
async def list_models(admin: Admin, db: DB) -> dict[str, Any]:
    rows = await model_catalog.ordered(db)
    return {"models": [model_catalog.public(row) for row in rows],
            "tiers": [{"value": key, "label": label} for key, label
                      in model_catalog.TIER_LABELS.items()],
            "global": ai_config.public(*await ai_config.load(db))}


@admin_router.post("/models", status_code=201)
async def create_model(body: dict[str, Any], request: Request, admin: Admin, db: DB,
                       user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    try:
        values = model_catalog.clean_patch(body)
    except (model_catalog.ModelError, ai_config.ConfigError) as exc:
        raise HTTPException(status_code=400, detail={"code": "bad_model_value",
                                                    "message": str(exc)}) from exc
    name = values.get("name", "").strip()
    model_id = values.get("model", "").strip()
    if not name or not model_id:
        raise HTTPException(status_code=400, detail={"code": "bad_model_value",
                                                    "message": "Cần tên hiển thị và định danh model."})
    if await db.scalar(select(AiModel).where(AiModel.name == name)):
        raise HTTPException(status_code=409, detail={"code": "model_exists",
                                                    "message": "Tên model này đã có."})
    # The first model an admin adds is the one the chat uses by default; after that the
    # flag is an explicit choice, otherwise a catalogue with two rows has no clear default.
    first_model = (await db.scalar(select(func.count(AiModel.id)))) == 0
    created = AiModel(id=new_id(), name=name, model=model_id, api_key=values.get("api_key", ""),
                      base_url=values.get("base_url", ""), tier=values.get("tier", "can-bang"),
                      max_tokens=values.get("max_tokens", 8000),
                      temperature=values.get("temperature", 0.1),
                      json_mode=values.get("json_mode", True),
                      is_default=values.get("is_default", first_model),
                      is_active=values.get("is_active", True), note=values.get("note", ""))
    db.add(created)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail={"code": "model_exists",
                                                    "message": "Tên model này đã có."}) from exc
    if created.is_default:
        await _clear_other_defaults(db, created.id)
    await audit.record(db, "admin_model_created", user_id=admin.id, ip=audit.client_ip(request),
                       detail={"name": created.name, "model": created.model,
                               "key_present": bool(created.api_key)})
    return {"model": model_catalog.public(created)}


@admin_router.put("/models/{model_row_id}")
async def update_model(model_row_id: str, body: dict[str, Any], request: Request, admin: Admin,
                       db: DB, user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    row = await db.get(AiModel, model_row_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                    "message": "Không tìm thấy model này."})
    try:
        values = model_catalog.clean_patch(body)
    except (model_catalog.ModelError, ai_config.ConfigError) as exc:
        raise HTTPException(status_code=400, detail={"code": "bad_model_value",
                                                    "message": str(exc)}) from exc
    if "name" in values and values["name"] != row.name:
        if await db.scalar(select(AiModel).where(AiModel.name == values["name"])):
            raise HTTPException(status_code=409, detail={"code": "model_exists",
                                                        "message": "Tên model này đã có."})
    model_catalog.apply(row, values)
    await db.commit()
    if row.is_default:
        await _clear_other_defaults(db, row.id)
    await audit.record(db, "admin_model_updated", user_id=admin.id, ip=audit.client_ip(request),
                       detail={"model": row.id, "fields": sorted(
                           key for key in values if key != "api_key")})
    return {"ok": True, "model": model_catalog.public(row)}


@admin_router.delete("/models/{model_row_id}")
async def delete_model(model_row_id: str, request: Request, admin: Admin, db: DB,
                       user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    row = await db.get(AiModel, model_row_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                    "message": "Không tìm thấy model này."})
    name = row.name
    await db.delete(row)
    await db.commit()
    await audit.record(db, "admin_model_deleted", user_id=admin.id, ip=audit.client_ip(request),
                       detail={"name": name})
    return {"ok": True}


@admin_router.post("/models/{model_row_id}/test")
async def test_model(model_row_id: str, request: Request, admin: Admin, db: DB,
                     client: Annotated[httpx.AsyncClient, Depends(get_http)],
                     user: Annotated[User, Depends(csrf_protect)]) -> dict[str, Any]:
    """One tiny completion with this row's settings, so a bad edit shows up here."""
    values, row = await model_catalog.resolve(db, model_row_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                    "message": "Không tìm thấy model này."})
    if not values["ai_base_url"] or not values["ai_api_key"]:
        return {"ok": False, "message": "Model này thiếu đường dẫn API hoặc API key."}
    return await _probe(db, admin, client, values, request)


@user_router.get("")
async def models_for_chat(user: Annotated[User, Depends(current_user)], db: DB) -> dict[str, Any]:
    """The picker list. Names and tiers only — no endpoint, no key."""
    rows = await model_catalog.ordered(db, active_only=True)
    return {"models": [{"id": row.id, "name": row.name, "tier": row.tier,
                        "tier_label": model_catalog.TIER_LABELS.get(row.tier, ""),
                        "is_default": row.is_default, "note": row.note} for row in rows]}


async def _probe(db: DB, admin: User, client: httpx.AsyncClient, values: dict[str, Any],
                 request: Request) -> dict[str, Any]:
    values = dict(values)
    values["ai_max_tokens"] = 16
    values["ai_timeout"] = ai_config.PROBE_DEADLINE_S
    provider = AIProvider(client, values)
    started = time.monotonic()
    try:
        completion = await asyncio.wait_for(
            provider.complete([{"role": "user", "content": "Trả lời đúng một từ: OK"}]),
            timeout=ai_config.PROBE_DEADLINE_S,
        )
    except asyncio.TimeoutError:
        await audit.record(db, "admin_model_tested", user_id=admin.id,
                           ip=audit.client_ip(request),
                           detail={"ok": False, "model": values["ai_model"],
                                   "error": f"Hết thời gian chờ {int(ai_config.PROBE_DEADLINE_S)}s"})
        return {"ok": False, "message": ai_config.PROBE_TIMEOUT_MESSAGE}
    except AIError as exc:
        await audit.record(db, "admin_model_tested", user_id=admin.id,
                           ip=audit.client_ip(request),
                           detail={"ok": False, "model": values["ai_model"],
                                   "error": str(exc)[:200]})
        return {"ok": False, "message": str(exc)[:300]}
    latency = int((time.monotonic() - started) * 1000)
    await audit.record(db, "admin_model_tested", user_id=admin.id, ip=audit.client_ip(request),
                       detail={"ok": True, "model": values["ai_model"], "latency_ms": latency})
    return {"ok": True, "latency_ms": latency, "reply": clean_text(completion.text, 120)}


async def _clear_other_defaults(db: DB, keep_id: str) -> None:
    """Exactly one default: a second row marked default must switch the others off."""
    for other in await db.scalars(select(AiModel).where(AiModel.id != keep_id,
                                                       AiModel.is_default.is_(True))):
        other.is_default = False
    await db.commit()


def _plan_code(plans: list[Plan], plan_id: str | None) -> str:
    if not plan_id:
        return ""
    for plan in plans:
        if plan.id == plan_id:
            return plan.code
    return ""
