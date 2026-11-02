"""Mandatory test 11 — the admin console over HTTP.

Tests 1-10 cover the runtime. This one covers what the 8392 dashboard drives: packages,
discount codes, public site copy, the model catalogue, statistics, host gauges, logs,
limits and user records. Three rules run through every case:

  * a signed-in normal user gets none of it — every admin route answers 403;
  * a secret written through these routes never comes back (a model's API key);
  * the commercial numbers an admin sets are the numbers the platform enforces, so a
    package that promises chat rooms is checked by opening real sessions.

The site row and the limits row belong to the deployment, not to the test: both are
snapshotted and restored, and every package, code, model or session made here is
deleted again.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from helpers import BASE_URL

from app import billing, quota, site
from app import logs as app_logs
from app.ai import models as model_catalog

ADMIN = f"{BASE_URL}/api/admin"
SITE_KEYS = tuple(site.DEFAULTS)
SERVICE_STATES = {"ok", "error", "stale", "unknown"}
# RANGES starts memory_mb at 1024: a smaller sandbox cannot run LibreOffice, so the
# console refuses it instead of clamping it.
SAFE_MEMORY_MB = 2048


async def error_code(response: httpx.Response) -> str:
    """Every rejected write names itself, so the UI can react without parsing prose."""
    assert response.status_code >= 400, (response.status_code, response.text)
    body = response.json()
    assert "error" in body, body
    return body["error"]["code"]


def in_the_future(days: int = 2) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M")


def in_the_past(days: int = 1) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M")


@pytest.fixture
async def restored_site(admin):
    """Put the public copy back exactly as the deployment had it."""
    before = (await admin.client.get(f"{ADMIN}/site", headers=admin.headers())).json()["site"]
    yield before
    patch = {key: before[key] for key in SITE_KEYS if key in before}
    await admin.client.put(f"{ADMIN}/site", json=patch, headers=admin.headers())


@pytest.fixture
async def restored_limits(admin):
    """Same for the platform limits row: a run must not retune the real machine.

    The restore sends the whole effective view back, which is what the Limits tab does
    on every save, so it writes the same numbers an operator would have.
    """
    body = (await admin.client.get(f"{ADMIN}/limits", headers=admin.headers())).json()
    platform = dict(body["platform"])
    yield platform
    await admin.client.put(f"{ADMIN}/limits", json=platform, headers=admin.headers())


# ------------------------------------------------------------------------ packages
@pytest.mark.asyncio
async def test_plans_carry_membership_units_and_the_chat_room_promise(admin):
    body = (await admin.client.get(f"{ADMIN}/plans", headers=admin.headers())).json()
    plans = body["plans"]
    by_code = {p["code"]: p for p in plans}

    # The starter catalogue the platform was seeded with. An admin can reprice these, so
    # the test only requires them to still exist and stay inside the enforced ranges.
    for code in ("free", "ca-nhan", "nhom"):
        assert code in by_code, sorted(by_code)

    for plan in plans:
        assert plan["period_label"], plan
        assert isinstance(plan["users"], int) and plan["users"] >= 0, plan
        assert plan["price"] >= 0, plan
        for key, value in plan["limits"].items():
            assert key in quota.ALL_KEYS, (key, plan["code"])
            low, high = quota.RANGES[key]
            assert low <= value <= high, (key, value, plan["code"])

    # "đang có 2 phòng là khá ít" — the paid packages have to promise more than that,
    # because test_plan_limits_set_real_chat_rooms holds them to it.
    assert by_code["ca-nhan"]["limits"].get("max_sessions", 0) >= 5, plans
    assert by_code["free"]["limits"].get("max_sessions", 0) >= 1, plans

    schema = {item["key"]: item for item in body["limit_schema"]}
    assert set(schema) == set(quota.ALL_KEYS), sorted(set(quota.ALL_KEYS) - set(schema))
    assert {p["value"] for p in body["periods"]} == set(billing.PERIOD_LABELS)
    assert schema["memory_mb"]["unit"] == "MB"
    assert schema["memory_mb"]["sandbox"] is True
    assert schema["max_sessions"]["sandbox"] is False


@pytest.mark.asyncio
async def test_plan_crud_rejects_bad_values_and_protects_members(admin, make_user):
    tag = uuid.uuid4().hex[:8]
    code = f"tt{tag}"
    plan_id = ""
    try:
        for payload in (
            {"code": code, "period": "thang"},
            {"code": code, "period": "month", "price": -1},
            {"code": code, "period": "month", "mau": 1},
            {"code": code, "period": "month", "limits": {"memory_mb": 64}},
            {"period": "month"},
        ):
            rejected = await admin.client.post(f"{ADMIN}/plans", json=payload,
                                               headers=admin.headers())
            assert await error_code(rejected) == "bad_plan_value", rejected.text

        created = await admin.client.post(
            f"{ADMIN}/plans",
            json={"code": f"TT{tag}", "name": "Gói thử nghiệm", "period": "week",
                  "price": 50_000, "limits": {"max_sessions": 3, "memory_mb": SAFE_MEMORY_MB}},
            headers=admin.headers())
        assert created.status_code == 201, created.text
        plan = created.json()["plan"]
        plan_id = plan["id"]
        assert plan["code"] == code, plan                   # lower-cased server side
        assert plan["period_label"] == "Theo tuần", plan
        assert plan["limits"] == {"max_sessions": 3, "memory_mb": SAFE_MEMORY_MB}, plan

        dupe = await admin.client.post(f"{ADMIN}/plans", json={"code": code, "period": "month"},
                                       headers=admin.headers())
        assert dupe.status_code == 409, dupe.text
        assert await error_code(dupe) == "plan_exists"

        # A session cookie is not permission to write: the CSRF header is checked too.
        no_csrf = await admin.client.post(f"{ADMIN}/plans", json={"code": f"zz{tag}"})
        assert no_csrf.status_code == 403, no_csrf.text
        assert await error_code(no_csrf) == "csrf_failed"

        renamed = await admin.client.put(f"{ADMIN}/plans/{plan_id}",
                                         json={"price": 66_000, "name": None},
                                         headers=admin.headers())
        assert renamed.status_code == 200, renamed.text
        assert renamed.json()["plan"]["price"] == 66_000, renamed.text
        assert renamed.json()["plan"]["name"] == "Gói thử nghiệm", "null phải giữ giá trị cũ"

        member = await make_user()
        assigned = await admin.client.patch(f"{ADMIN}/users/{member.id}", json={"plan_id": plan_id},
                                            headers=admin.headers())
        assert assigned.status_code == 200, assigned.text
        assert assigned.json()["user"]["plan_id"] == plan_id

        listed = (await admin.client.get(f"{ADMIN}/plans", headers=admin.headers())).json()
        assert next(p for p in listed["plans"] if p["id"] == plan_id)["users"] == 1, listed

        blocked = await admin.client.delete(f"{ADMIN}/plans/{plan_id}", headers=admin.headers())
        assert blocked.status_code == 409, blocked.text
        assert await error_code(blocked) == "plan_in_use"
        assert blocked.json()["error"]["users"] == 1, blocked.text

        # Unassign the member first, and the package really goes away.
        unassigned = await admin.client.patch(f"{ADMIN}/users/{member.id}", json={"plan_id": ""},
                                              headers=admin.headers())
        assert unassigned.status_code == 200, unassigned.text
        assert unassigned.json()["user"]["plan_id"] is None, unassigned.text
        removed = await admin.client.delete(f"{ADMIN}/plans/{plan_id}", headers=admin.headers())
        assert removed.status_code == 200, removed.text
        plan_id = ""
        assert (await admin.client.delete(f"{ADMIN}/plans/{code}",
                                          headers=admin.headers())).status_code == 404
        after = (await admin.client.get(f"{ADMIN}/plans", headers=admin.headers())).json()
        assert code not in {p["code"] for p in after["plans"]}
    finally:
        if plan_id:
            await admin.client.delete(f"{ADMIN}/plans/{plan_id}", headers=admin.headers())


# ------------------------------------------------------------------------ coupons
@pytest.mark.asyncio
async def test_coupons_price_a_plan_and_clear_their_own_rules(admin):
    plans = (await admin.client.get(f"{ADMIN}/plans", headers=admin.headers())).json()["plans"]
    by_code = {p["code"]: p for p in plans}
    ca_nhan = by_code["ca-nhan"]
    base = ca_nhan["price"]
    ids: list[str] = []
    try:
        percent = await admin.client.post(
            f"{ADMIN}/coupons",
            json={"code": f"giama{uuid.uuid4().hex[:6]}", "kind": "percent", "value": 20,
                  "plan_id": ca_nhan["id"], "note": "test"},
            headers=admin.headers())
        assert percent.status_code == 201, percent.text
        coupon = percent.json()["coupon"]
        ids.append(coupon["id"])
        assert coupon["code"] == coupon["code"].upper(), coupon
        assert coupon["plan_id"] == ca_nhan["id"], coupon

        priced = await admin.client.post(f"{ADMIN}/coupons/quote",
                                         json={"plan_code": "ca-nhan",
                                               "coupon_code": coupon["code"]},
                                         headers=admin.headers())
        assert priced.status_code == 200, priced.text
        result = priced.json()
        assert result["discount"] == int(round(base * 0.2)), result
        assert result["final_price"] == base - result["discount"], result
        assert result["coupon"]["code"] == coupon["code"], result

        plain = await admin.client.post(f"{ADMIN}/coupons/quote", json={"plan_code": "ca-nhan"},
                                         headers=admin.headers())
        assert plain.json()["final_price"] == base, plain.text
        assert plain.json()["coupon"] is None, plain.text

        # A code written for one package must not discount another.
        mismatch = await admin.client.post(f"{ADMIN}/coupons/quote",
                                           json={"plan_code": "free",
                                                 "coupon_code": coupon["code"]},
                                           headers=admin.headers())
        assert await error_code(mismatch) == "coupon_plan_mismatch", mismatch.text

        missing = await admin.client.post(f"{ADMIN}/coupons/quote", json={"plan_code": "khong-co"},
                                          headers=admin.headers())
        assert missing.status_code == 404, missing.text

        # Money off is capped at the price: no package can go negative.
        cash = await admin.client.post(
            f"{ADMIN}/coupons",
            json={"code": f"tien{uuid.uuid4().hex[:6]}", "kind": "amount",
                  "value": base + 1_000},
            headers=admin.headers())
        assert cash.status_code == 201, cash.text
        cash_coupon = cash.json()["coupon"]
        ids.append(cash_coupon["id"])
        floored = await admin.client.post(f"{ADMIN}/coupons/quote",
                                          json={"plan_code": "ca-nhan",
                                                "coupon_code": cash_coupon["code"]},
                                          headers=admin.headers())
        assert floored.json()["discount"] == base, floored.text
        assert floored.json()["final_price"] == 0, floored.text

        # "" is how the dashboard clears a rule: an omitted key keeps the stored value,
        # and so does null, because these PUT bodies are partial updates.
        cleared = await admin.client.put(f"{ADMIN}/coupons/{coupon['id']}",
                                         json={"plan_id": "", "note": "đã sửa", "value": None},
                                         headers=admin.headers())
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["coupon"]["plan_id"] is None, cleared.text
        assert cleared.json()["coupon"]["note"] == "đã sửa", cleared.text
        assert cleared.json()["coupon"]["value"] == 20, "null phải giữ nguyên giá trị cũ"

        listed = (await admin.client.get(f"{ADMIN}/coupons", headers=admin.headers())).json()
        row = next(c for c in listed["coupons"] if c["id"] == coupon["id"])
        assert row["plan_code"] == "", row
        assert {p["code"] for p in listed["plans"]} >= {"free", "ca-nhan"}
        assert listed["kinds"] == list(billing.KINDS), listed["kinds"]

        for payload in ({"code": "ab", "kind": "percent", "value": 10},
                        {"code": "ok123", "kind": "ty-le", "value": 10},
                        {"code": "ok124", "kind": "percent", "value": -5}):
            bad = await admin.client.post(f"{ADMIN}/coupons", json=payload,
                                          headers=admin.headers())
            assert await error_code(bad) == "bad_coupon_value", bad.text

        ghost = await admin.client.put(f"{ADMIN}/coupons/{coupon['id']}",
                                       json={"plan_id": "khong-ton-tai"}, headers=admin.headers())
        assert ghost.status_code == 404, ghost.text
    finally:
        for coupon_id in ids:
            await admin.client.delete(f"{ADMIN}/coupons/{coupon_id}", headers=admin.headers())


@pytest.mark.asyncio
async def test_coupon_window_and_active_flag_are_enforced(admin):
    code = f"cd{uuid.uuid4().hex[:8]}"
    coupon_id = ""
    try:
        future = await admin.client.post(
            f"{ADMIN}/coupons",
            json={"code": code, "kind": "percent", "value": 50, "starts_at": in_the_future()},
            headers=admin.headers())
        assert future.status_code == 201, future.text
        coupon_id = future.json()["coupon"]["id"]
        assert future.json()["coupon"]["starts_at"], future.text

        early = await admin.client.post(f"{ADMIN}/coupons/quote",
                                        json={"plan_code": "nhom", "coupon_code": code},
                                        headers=admin.headers())
        assert await error_code(early) == "coupon_not_started", early.text

        # Clearing the window brings the code back into scope immediately.
        opened = await admin.client.put(f"{ADMIN}/coupons/{coupon_id}", json={"starts_at": ""},
                                        headers=admin.headers())
        assert opened.status_code == 200, opened.text
        assert opened.json()["coupon"]["starts_at"] == "", opened.text
        usable = await admin.client.post(f"{ADMIN}/coupons/quote",
                                         json={"plan_code": "nhom", "coupon_code": code},
                                         headers=admin.headers())
        assert usable.status_code == 200, usable.text
        assert usable.json()["final_price"] < (await admin.client.get(
            f"{ADMIN}/plans", headers=admin.headers())).json()["plans"][-1]["price"] + 1

        ended = await admin.client.put(f"{ADMIN}/coupons/{coupon_id}",
                                       json={"ends_at": in_the_past()}, headers=admin.headers())
        assert ended.status_code == 200, ended.text
        expired = await admin.client.post(f"{ADMIN}/coupons/quote",
                                          json={"plan_code": "nhom", "coupon_code": code},
                                          headers=admin.headers())
        assert await error_code(expired) == "coupon_expired", expired.text

        await admin.client.put(f"{ADMIN}/coupons/{coupon_id}", json={"ends_at": ""},
                               headers=admin.headers())
        off = await admin.client.put(f"{ADMIN}/coupons/{coupon_id}", json={"is_active": False},
                                     headers=admin.headers())
        assert off.status_code == 200, off.text
        stopped = await admin.client.post(f"{ADMIN}/coupons/quote",
                                          json={"plan_code": "nhom", "coupon_code": code},
                                          headers=admin.headers())
        assert await error_code(stopped) == "coupon_inactive", stopped.text

        bad_date = await admin.client.put(f"{ADMIN}/coupons/{coupon_id}",
                                          json={"ends_at": "02/11/2026"}, headers=admin.headers())
        assert await error_code(bad_date) == "bad_coupon_value", bad_date.text
    finally:
        if coupon_id:
            await admin.client.delete(f"{ADMIN}/coupons/{coupon_id}", headers=admin.headers())


# ------------------------------------------------------------------- public site copy
@pytest.mark.asyncio
async def test_site_copy_is_public_and_validated(admin, restored_site):
    async with httpx.AsyncClient(timeout=30) as anon:
        public = await anon.get(f"{BASE_URL}/api/site")
        assert public.status_code == 200, public.text
        body = public.json()
        assert set(body) == set(SITE_KEYS) | {"updated_at"}, sorted(body)

    patched = await admin.client.put(
        f"{ADMIN}/site",
        json={"site_title": "Agent Studio Test", "announcement_enabled": True,
              "announcement_text": "Bảo trì lúc 1 giờ sáng", "announcement_level": "warning",
              "announcement_dismiss_hours": 6, "footer_text": "Bản quyền thử nghiệm"},
        headers=admin.headers())
    assert patched.status_code == 200, patched.text
    saved = patched.json()["site"]
    assert saved["site_title"] == "Agent Studio Test", saved
    assert saved["announcement_enabled"] is True, saved
    assert saved["announcement_level"] == "warning", saved
    assert saved["announcement_dismiss_hours"] == 6, saved

    async with httpx.AsyncClient(timeout=30) as anon:
        seen = (await anon.get(f"{BASE_URL}/api/site")).json()
    assert seen["announcement_text"] == "Bảo trì lúc 1 giờ sáng", seen

    # An announcement with no text cannot stay switched on: the banner would render empty.
    empty = await admin.client.put(f"{ADMIN}/site",
                                   json={"announcement_text": "  ",
                                         "announcement_enabled": True},
                                   headers=admin.headers())
    assert empty.status_code == 200, empty.text
    assert empty.json()["site"]["announcement_enabled"] is False, empty.text

    ok_links = await admin.client.put(
        f"{ADMIN}/site",
        json={"footer_links": [{"label": "Trang chủ", "href": "/"},
                               {"label": "Web", "href": "https://adtwalf.io.vn"},
                               {"label": "Mail", "href": "mailto:ho@adtwalf.io.vn"}]},
        headers=admin.headers())
    assert ok_links.status_code == 200, ok_links.text
    assert len(ok_links.json()["site"]["footer_links"]) == 3, ok_links.text

    # All of these read as off-site in a browser even though the first two start with the
    # "/" that is supposed to mark an internal link.
    for href in ("//evil.example", "/\\evil.example", "javascript:alert(1)",
                 "http://x.example", "data:text/html,x"):
        hostile = await admin.client.put(f"{ADMIN}/site",
                                         json={"footer_links": [{"label": "a", "href": href}]},
                                         headers=admin.headers())
        assert await error_code(hostile) == "bad_site_value", (href, hostile.text)

    too_many = await admin.client.put(
        f"{ADMIN}/site",
        json={"footer_links": [{"label": str(i), "href": "/"} for i in range(site.MAX_LINKS + 1)]},
        headers=admin.headers())
    assert await error_code(too_many) == "bad_site_value", too_many.text

    unknown_key = await admin.client.put(f"{ADMIN}/site", json={"admin_password": "x"},
                                         headers=admin.headers())
    assert await error_code(unknown_key) == "bad_site_value", unknown_key.text
    nothing = await admin.client.put(f"{ADMIN}/site", json={}, headers=admin.headers())
    assert nothing.status_code == 400, nothing.text
    bad_hours = await admin.client.put(f"{ADMIN}/site", json={"announcement_dismiss_hours": 0},
                                       headers=admin.headers())
    assert await error_code(bad_hours) == "bad_site_value", bad_hours.text
    bad_email = await admin.client.put(f"{ADMIN}/site", json={"support_email": "khong phai email"},
                                       headers=admin.headers())
    assert await error_code(bad_email) == "bad_site_value", bad_email.text

    restored = await admin.client.put(f"{ADMIN}/site",
                                      json={k: restored_site[k] for k in SITE_KEYS},
                                      headers=admin.headers())
    assert restored.status_code == 200, restored.text
    assert restored.json()["site"]["site_title"] == restored_site["site_title"], restored.text
    assert restored.json()["site"]["footer_links"] == restored_site["footer_links"]


# ------------------------------------------------------------------ model catalogue
@pytest.mark.asyncio
async def test_model_catalogue_never_returns_the_api_key(admin, make_user):
    before = (await admin.client.get(f"{ADMIN}/models", headers=admin.headers())).json()
    baseline_ids = {m["id"] for m in before["models"]}
    # The second row inherits the live global settings, so marking it default for a
    # moment cannot send a real chat to a model that does not exist.
    global_ai = (await admin.client.get(f"{ADMIN}/ai", headers=admin.headers())).json()["ai"]
    tag = uuid.uuid4().hex[:8]
    secret = f"sk-test-{tag}-khong-duoc-tra-ve"
    ids: list[str] = []
    try:
        created = await admin.client.post(
            f"{ADMIN}/models",
            json={"name": f"test-a-{tag}", "model": "model-a", "api_key": secret,
                  "tier": "tiet-kiem", "max_tokens": 4000, "temperature": 0.3,
                  "is_default": False},
            headers=admin.headers())
        assert created.status_code == 201, created.text
        row = created.json()["model"]
        ids.append(row["id"])
        assert row["key_present"] is True, row
        assert "api_key" not in row, sorted(row)
        assert secret not in created.text, "khoá API bị trả về khi tạo model"
        assert row["tier_label"] == "Tiết kiệm", row

        second = await admin.client.post(
            f"{ADMIN}/models",
            json={"name": f"test-b-{tag}", "model": global_ai["model"], "tier": "manh-nhat",
                  "is_default": False},
            headers=admin.headers())
        assert second.status_code == 201, second.text
        second_id = second.json()["model"]["id"]
        ids.append(second_id)
        assert second.json()["model"]["key_present"] is False, second.text

        dupe = await admin.client.post(f"{ADMIN}/models", json={"name": f"test-a-{tag}",
                                                                "model": "x"},
                                       headers=admin.headers())
        assert dupe.status_code == 409, dupe.text

        for payload in ({"tier": "max-th"}, {"ten": "khong phai khoa"}, {"is_default": "yes"}):
            rejected = await admin.client.post(f"{ADMIN}/models",
                                               json={"name": f"test-c-{tag}", "model": "x",
                                                     **payload},
                                               headers=admin.headers())
            assert await error_code(rejected) == "bad_model_value", rejected.text

        made_default = await admin.client.put(f"{ADMIN}/models/{second_id}",
                                              json={"is_default": True}, headers=admin.headers())
        assert made_default.status_code == 200, made_default.text
        listed = (await admin.client.get(f"{ADMIN}/models", headers=admin.headers())).json()
        defaults = [m["id"] for m in listed["models"] if m["is_default"]]
        assert defaults == [second_id], defaults
        assert {t["value"] for t in listed["tiers"]} == set(model_catalog.TIER_LABELS), listed
        assert secret not in json.dumps(listed, ensure_ascii=False)
        assert all("api_key" not in m for m in listed["models"]), listed["models"]

        emptied = await admin.client.put(f"{ADMIN}/models/{row['id']}", json={"api_key": ""},
                                         headers=admin.headers())
        assert emptied.status_code == 200, emptied.text
        assert emptied.json()["model"]["key_present"] is False, emptied.text

        # A model with a blank endpoint falls back to the global configuration, so an
        # incomplete row still answers instead of failing every chat turn.
        resolved = await admin.client.post(f"{ADMIN}/models/{row['id']}/test",
                                           json={}, headers=admin.headers())
        assert resolved.status_code in (200, 400), resolved.text

        viewer = await make_user()
        picker = await viewer.client.get(f"{BASE_URL}/api/models", headers=viewer.headers())
        assert picker.status_code == 200, picker.text
        for item in picker.json()["models"]:
            assert set(item) == {"id", "name", "tier", "tier_label", "is_default",
                                 "note"}, item
        assert secret not in picker.text, picker.text
    finally:
        for model_id in ids:
            await admin.client.delete(f"{ADMIN}/models/{model_id}", headers=admin.headers())
        after = (await admin.client.get(f"{ADMIN}/models", headers=admin.headers())).json()
        assert {m["id"] for m in after["models"]} == baseline_ids, after["models"]


# -------------------------------------------------------------------- stats & gauges
@pytest.mark.asyncio
async def test_stats_returns_every_day_in_the_window(admin):
    body = (await admin.client.get(f"{ADMIN}/stats", params={"days": 7},
                                   headers=admin.headers())).json()
    assert body["days"] == 7, body["days"]
    days = [row["day"] for row in body["series"]]
    assert len(days) == 7, days
    assert days == sorted(days), days
    assert (datetime.strptime(days[-1], "%Y-%m-%d")
            - datetime.strptime(days[0], "%Y-%m-%d")).days == 6, days
    for row in body["series"]:
        assert set(row) == {"day", "sessions", "messages", "user_messages", "tool_calls",
                            "denials", "errors", "tokens"}, row
        assert row["user_messages"] <= row["messages"], row
        assert row["denials"] <= row["tool_calls"], row
    assert sum(r["tool_calls"] for r in body["series"]) == body["totals"]["tool_calls"]
    assert set(body["totals"]) == {"sessions", "messages", "user_messages", "tool_calls",
                                   "denials", "errors", "tokens", "estimated_days"}
    assert len(body["top_tools"]) <= 8 and len(body["top_users"]) <= 8
    for tool in body["top_tools"]:
        assert set(tool) == {"tool", "calls", "denied"}, tool
        assert tool["denied"] <= tool["calls"], tool

    clamped_high = (await admin.client.get(f"{ADMIN}/stats", params={"days": 999},
                                           headers=admin.headers())).json()
    assert clamped_high["days"] == 90 and len(clamped_high["series"]) == 90
    clamped_low = (await admin.client.get(f"{ADMIN}/stats", params={"days": 1},
                                          headers=admin.headers())).json()
    assert clamped_low["days"] == 2


@pytest.mark.asyncio
async def test_metrics_reports_the_host_without_a_terminal(admin):
    body = (await admin.client.get(f"{ADMIN}/metrics", headers=admin.headers())).json()
    assert body["ok"] is True, body
    cpu = body["cpu"]
    assert cpu["cores"] >= 1, cpu
    assert cpu["percent"] >= 0, cpu
    # The gauge is load-derived, so it can legitimately pass 100 %; what matters is that
    # the dashboard is shown the manager's own number and not a second calculation.
    assert cpu["percent"] == round(100 * cpu["load_1m"] / max(1, cpu["cores"]), 1), cpu

    memory = body["memory"]
    assert memory["total_mb"] > 0, memory
    assert memory["available_mb"] <= memory["total_mb"], memory
    assert memory["used_mb"] == memory["total_mb"] - memory["available_mb"], memory
    assert 0 <= memory["percent"] <= 100, memory

    assert body["disk"]["total_gb"] >= body["disk"]["used_gb"], body["disk"]
    assert body["sandboxes"]["running"] <= body["sandboxes"]["total"], body["sandboxes"]
    assert body["sandboxes"]["cap"] >= 1, body["sandboxes"]
    assert body["sandboxes"]["runtime_available"] is True, body["sandboxes"]

    services = {item["name"]: item["status"] for item in body["services"]}
    assert set(services) == {"database", "redis", "sandbox-manager", "cleanup-worker"}, services
    assert services["database"] == "ok", services
    assert services["redis"] == "ok", services
    assert services["sandbox-manager"] == "ok", services
    assert services["cleanup-worker"] in SERVICE_STATES, services


@pytest.mark.asyncio
async def test_logs_terminal_tails_filters_and_streams(admin):
    tail = (await admin.client.get(f"{ADMIN}/logs", params={"limit": 50},
                                   headers=admin.headers())).json()["lines"]
    assert len(tail) <= 50, len(tail)
    for line in tail:
        assert {"t", "lv", "proc", "src", "msg"} <= set(line), line
        assert line["lv"] in app_logs.LEVELS, line

    # An admin write has to show up in the terminal, otherwise the pane is a still image.
    marker = uuid.uuid4().hex[:8]
    plan = await admin.client.post(f"{ADMIN}/plans", json={"code": f"lg{marker}",
                                                           "period": "day", "price": 1},
                                   headers=admin.headers())
    assert plan.status_code == 201, plan.text
    plan_id = plan.json()["plan"]["id"]
    seen = ""
    try:
        for _ in range(20):
            await asyncio.sleep(1)
            body = (await admin.client.get(f"{ADMIN}/logs", params={"limit": 500},
                                           headers=admin.headers())).json()["lines"]
            seen = next((line["msg"] for line in body if marker in line["msg"]), "")
            if seen:
                break
    finally:
        await admin.client.delete(f"{ADMIN}/plans/{plan_id}", headers=admin.headers())
    assert seen, f"không thấy dòng log của thao tác gói {marker}"

    errors = (await admin.client.get(f"{ADMIN}/logs", params={"level": "ERROR", "limit": 100},
                                     headers=admin.headers())).json()["lines"]
    assert all(line["lv"] == "ERROR" for line in errors), errors[:3]
    bad = await admin.client.get(f"{ADMIN}/logs", params={"level": "louder"},
                                 headers=admin.headers())
    assert await error_code(bad) == "bad_level", bad.text

    # The realtime feed authenticates with the session cookie — nothing else.
    async with httpx.AsyncClient(timeout=10) as anon:
        async with anon.stream("GET", f"{ADMIN}/logs/stream") as response:
            assert response.status_code in (401, 403), response.status_code
    async with admin.client.stream("GET", f"{ADMIN}/logs/stream",
                                   headers=admin.headers()) as response:
        assert response.status_code == 200, response.status_code
        assert "text/event-stream" in response.headers["content-type"], response.headers
        first = ""
        async for chunk in response.aiter_lines():
            if chunk.strip():
                first = chunk
                break
        assert first.startswith(("data:", ":")), first
        if first.startswith("data:"):
            frame = json.loads(first[len("data:"):])
            assert frame["type"] == "line" and {"t", "lv", "msg"} <= set(frame), frame


# --------------------------------------------------------------------------- limits
@pytest.mark.asyncio
async def test_limits_keep_untouched_keys_and_reject_out_of_range(admin, restored_limits):
    body = (await admin.client.get(f"{ADMIN}/limits", headers=admin.headers())).json()
    assert set(body["schema"][0]) == {"key", "label", "min", "max", "unit", "sandbox"}
    assert {item["key"] for item in body["schema"]} == set(quota.ALL_KEYS)
    assert set(body["limits"]) == set(quota.ALL_KEYS), sorted(set(quota.ALL_KEYS)
                                                              - set(body["limits"]))
    platform = body["platform"]
    assert set(platform) == set(quota.ALL_KEYS), sorted(platform)

    for payload in ({"memory_mb": 99_999_999}, {"tương_lai": 5}, {}, {"max_sessions": True},
                    {"messages_per_hour": "60"}):
        rejected = await admin.client.put(f"{ADMIN}/limits", json=payload,
                                          headers=admin.headers())
        assert await error_code(rejected) == "bad_limit", (payload, rejected.text)
        unchanged = (await admin.client.get(f"{ADMIN}/limits",
                                            headers=admin.headers())).json()["platform"]
        assert unchanged == platform, payload

    changed = await admin.client.put(f"{ADMIN}/limits", json={"messages_per_hour": 33},
                                     headers=admin.headers())
    assert changed.status_code == 200, changed.text
    after = (await admin.client.get(f"{ADMIN}/limits", headers=admin.headers())).json()["platform"]
    assert after["messages_per_hour"] == 33, after
    for key, value in platform.items():
        if key != "messages_per_hour":
            assert after[key] == value, (key, after[key], value)


# ---------------------------------------------------------------------- user records
@pytest.mark.asyncio
async def test_admin_user_records_report_plan_quota_and_self_locks(admin, make_user):
    plans = (await admin.client.get(f"{ADMIN}/plans", headers=admin.headers())).json()["plans"]
    plan = plans[-1]
    member = await make_user()

    patched = await admin.client.patch(
        f"{ADMIN}/users/{member.id}",
        json={"plan_id": plan["id"], "quota": {"max_sessions": 4, "memory_mb": SAFE_MEMORY_MB}},
        headers=admin.headers())
    assert patched.status_code == 200, patched.text
    assert patched.json()["user"]["plan_id"] == plan["id"], patched.text
    assert patched.json()["user"]["quota"] == {"max_sessions": 4,
                                               "memory_mb": SAFE_MEMORY_MB}, patched.text

    listed = (await admin.client.get(f"{ADMIN}/users", headers=admin.headers())).json()["users"]
    row = next(u for u in listed if u["id"] == member.id)
    assert row["plan_name"] == plan["name"], row
    assert row["email"] == member.email and row["role"] == "user", row
    assert row["sessions"] >= 0 and isinstance(row["month_tokens"], int), row
    assert set(row) >= {"id", "email", "name", "role", "is_active", "quota", "plan_id",
                        "plan_name", "sessions", "sessions_active", "month_tokens",
                        "created_at"}, sorted(row)

    # Two layers guard the same field: the request model refuses a password that is too
    # short, and the hashing function refuses one bcrypt cannot take (over 72 bytes).
    too_short = await admin.client.post(
        f"{ADMIN}/users", json={"email": f"y-{uuid.uuid4().hex[:6]}@example.com",
                                "password": "123", "role": "user"}, headers=admin.headers())
    assert await error_code(too_short) == "invalid_request", too_short.text
    too_long = await admin.client.post(
        f"{ADMIN}/users", json={"email": f"z-{uuid.uuid4().hex[:6]}@example.com",
                               "password": "Aa1" + "x" * 90, "role": "user"},
        headers=admin.headers())
    assert await error_code(too_long) == "weak_password", too_long.text
    duplicate = await admin.client.post(f"{ADMIN}/users", json={"email": member.email,
                                                               "password": "Abcdef123!"},
                                        headers=admin.headers())
    assert await error_code(duplicate) == "email_exists", duplicate.text
    bad_email = await admin.client.post(f"{ADMIN}/users", json={"email": "khong-phai-email",
                                                               "password": "Abcdef123!"},
                                        headers=admin.headers())
    assert await error_code(bad_email) == "bad_email", bad_email.text
    ghost_plan = await admin.client.patch(f"{ADMIN}/users/{member.id}",
                                          json={"plan_id": "khong-ton-tai"},
                                          headers=admin.headers())
    assert ghost_plan.status_code == 404, ghost_plan.text
    bad_quota = await admin.client.patch(f"{ADMIN}/users/{member.id}",
                                         json={"quota": {"memory_mb": 64}},
                                         headers=admin.headers())
    assert await error_code(bad_quota) == "bad_quota", bad_quota.text

    self_row = next(u for u in listed if u["email"] == admin.email)
    demote = await admin.client.patch(f"{ADMIN}/users/{self_row['id']}", json={"role": "user"},
                                      headers=admin.headers())
    assert await error_code(demote) == "self_demotion", demote.text
    lock = await admin.client.patch(f"{ADMIN}/users/{self_row['id']}", json={"is_active": False},
                                    headers=admin.headers())
    assert await error_code(lock) == "self_disable", lock.text
    password = await admin.client.patch(f"{ADMIN}/users/{self_row['id']}",
                                        json={"password": "MotMatKhauMoi123!"},
                                        headers=admin.headers())
    assert await error_code(password) == "self_password", password.text
    still_admin = await admin.client.get(f"{BASE_URL}/api/auth/me", headers=admin.headers())
    assert still_admin.json()["user"]["role"] == "admin", still_admin.text


@pytest.mark.asyncio
async def test_plan_limits_set_real_chat_rooms(admin, make_user):
    """The dashboard's numbers are the enforced ones — every layer, over HTTP."""
    tag = uuid.uuid4().hex[:8]
    plan_id = ""
    member = None
    session_ids: list[str] = []
    try:
        plan = await admin.client.post(
            f"{ADMIN}/plans",
            json={"code": f"pp{tag}", "name": "Một phòng", "period": "month", "price": 0,
                  "limits": {"max_sessions": 1}},
            headers=admin.headers())
        assert plan.status_code == 201, plan.text
        plan_id = plan.json()["plan"]["id"]

        member = await make_user()
        assigned = await admin.client.patch(f"{ADMIN}/users/{member.id}", json={"plan_id": plan_id},
                                            headers=admin.headers())
        assert assigned.status_code == 200, assigned.text

        first = await member.client.post(f"{BASE_URL}/api/sessions", json={"title": "phong 1"},
                                         headers=member.headers())
        assert first.status_code == 201, first.text
        session_ids.append(first.json()["session"]["id"])

        second = await member.client.post(f"{BASE_URL}/api/sessions", json={"title": "phong 2"},
                                          headers=member.headers())
        assert second.status_code == 503, second.text
        assert second.json()["error"]["cap"] == 1, second.text
        assert second.json()["error"]["active"] == 1, second.text

        # The per-user override beats the package — how an admin grants one more room to
        # one account without repricing the plan for everyone.
        override = await admin.client.patch(f"{ADMIN}/users/{member.id}",
                                            json={"quota": {"max_sessions": 2}},
                                            headers=admin.headers())
        assert override.json()["user"]["quota"] == {"max_sessions": 2}, override.text
        third = await member.client.post(f"{BASE_URL}/api/sessions", json={"title": "phong 3"},
                                         headers=member.headers())
        assert third.status_code == 201, third.text
        session_ids.append(third.json()["session"]["id"])

        # Clearing the override drops the account back to the package, not to the
        # environment default: an empty object is a real replacement, not a no-op.
        cleared = await admin.client.patch(f"{ADMIN}/users/{member.id}", json={"quota": {}},
                                           headers=admin.headers())
        assert cleared.json()["user"]["quota"] == {}, cleared.text
        fourth = await member.client.post(f"{BASE_URL}/api/sessions", json={"title": "phong 4"},
                                          headers=member.headers())
        assert fourth.status_code == 503, fourth.text
        assert fourth.json()["error"]["cap"] == 1, fourth.text
    finally:
        if member is not None:
            for session_id in session_ids:
                await member.client.delete(f"{BASE_URL}/api/sessions/{session_id}",
                                           headers=member.headers())
        if plan_id:
            # The member is deleted by the make_user teardown, but that happens after this
            # finally block, so the package has to be detached from the account first.
            if member is not None:
                await admin.client.patch(f"{ADMIN}/users/{member.id}", json={"plan_id": ""},
                                         headers=admin.headers())
            await admin.client.delete(f"{ADMIN}/plans/{plan_id}", headers=admin.headers())


@pytest.mark.asyncio
async def test_overview_counts_the_commercial_surface(admin):
    body = (await admin.client.get(f"{ADMIN}/overview", headers=admin.headers())).json()
    assert body["sandbox"]["runtime"] == "runsc", body["sandbox"]
    assert body["sandbox"]["runtime_available"] is True, body["sandbox"]
    assert body["users_total"] >= 1 and body["plans_active"] >= 4, body
    assert isinstance(body["models_active"], int), body
    assert body["tokens_today"] >= 0 and body["messages_today"] >= 0
    assert set(body["limits"]) == set(quota.ALL_KEYS), sorted(body["limits"])
    assert "api_key" not in body["ai"], sorted(body["ai"])
    assert body["ai"]["key_present"] in (True, False), body["ai"]
    for event in body["security_events"]:
        # The dashboard flattens this before rendering it: a bare object would be a
        # React child error, and a missing key would blank the row.
        assert set(event) == {"id", "kind", "user_id", "session_id", "detail", "created_at"}, event
    for run in body["cleanup_runs"]:
        assert set(run) == {"id", "sessions_closed", "sandboxes_destroyed", "bytes_freed",
                            "error", "created_at"}, run
    sessions = (await admin.client.get(f"{ADMIN}/sessions", headers=admin.headers())).json()
    for item in sessions["sessions"]:
        assert {"id", "owner_email", "title", "status", "created_at", "expires_at",
                "remaining_seconds", "has_sandbox"} <= set(item), item
        assert item["remaining_seconds"] <= 24 * 3600, item
    audit_rows = (await admin.client.get(f"{ADMIN}/audit", params={"limit": 5,
                                                                  "kind": "admin_plan_created"},
                                         headers=admin.headers())).json()["events"]
    assert len(audit_rows) <= 5, audit_rows
    assert all(row["kind"] == "admin_plan_created" for row in audit_rows), audit_rows[:3]


# --------------------------------------------------------------------------- authz
ADMIN_SURFACE: list[tuple[str, str, Any]] = [
    ("GET", f"{ADMIN}/overview", None),
    ("GET", f"{ADMIN}/users", None),
    ("GET", f"{ADMIN}/plans", None),
    ("GET", f"{ADMIN}/coupons", None),
    ("POST", f"{ADMIN}/coupons/quote", {"plan_code": "free"}),
    ("GET", f"{ADMIN}/site", None),
    ("GET", f"{ADMIN}/models", None),
    ("GET", f"{ADMIN}/stats", None),
    ("GET", f"{ADMIN}/metrics", None),
    ("GET", f"{ADMIN}/logs", None),
    ("GET", f"{ADMIN}/limits", None),
    ("GET", f"{ADMIN}/audit", None),
    ("GET", f"{ADMIN}/sessions", None),
    ("POST", f"{ADMIN}/users", {"email": "x@example.com", "password": "Abcdef123!", "role": "user"}),
    ("PATCH", f"{ADMIN}/users/nobody", {"role": "admin"}),
    ("PUT", f"{ADMIN}/site", {"site_title": "tro tam"}),
    ("PUT", f"{ADMIN}/limits", {"max_sessions": 9}),
    ("POST", f"{ADMIN}/plans", {"code": "tro-tam", "period": "day"}),
    ("PUT", f"{ADMIN}/plans/tro-tam", {"price": 1}),
    ("POST", f"{ADMIN}/coupons", {"code": "tro-tam-1", "kind": "percent", "value": 1}),
    ("POST", f"{ADMIN}/models", {"name": "tro-tam", "model": "x"}),
    ("PUT", f"{ADMIN}/ai", {"ai_model": "tro-tam"}),
    ("POST", f"{ADMIN}/ai/test", {}),
    ("DELETE", f"{ADMIN}/plans/khong-ton-tai", None),
]

# Kept in sync with the dashboard's tabs: a route nobody checked is a route nobody owns.
COVERED = {(method, url) for method, url, _ in ADMIN_SURFACE}


@pytest.mark.asyncio
async def test_signed_in_user_cannot_reach_any_admin_route(make_user):
    member = await make_user()
    for method, url, payload in ADMIN_SURFACE:
        response = await member.client.request(method, url, json=payload,
                                               headers=member.headers())
        assert response.status_code == 403, (method, url, response.status_code, response.text)
        assert response.json()["error"]["code"] == "forbidden", response.text

    assert len(COVERED) == len(ADMIN_SURFACE), "the console surface has duplicate routes"

    # What a normal user *is* allowed: the public copy and the model picker, nothing else.
    assert (await member.client.get(f"{BASE_URL}/api/site")).status_code == 200
    assert (await member.client.get(f"{BASE_URL}/api/models",
                                    headers=member.headers())).status_code == 200


@pytest.mark.asyncio
async def test_anonymous_cannot_reach_any_admin_route():
    async with httpx.AsyncClient(timeout=30) as anon:
        for method, url, payload in ADMIN_SURFACE:
            response = await anon.request(method, url, json=payload)
            assert response.status_code == 401, (method, url, response.status_code, response.text)
        assert (await anon.get(f"{BASE_URL}/api/site")).status_code == 200
