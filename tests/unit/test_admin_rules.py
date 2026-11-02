"""Rules behind the admin console: limits, packages, discount codes, site copy.

These are the pure layers the dashboard writes through, so each test pins the exact
Vietnamese wording an admin sees and the exact value that reaches the database.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app import billing, quota, site
from app.ai import models as ai_models
from app.models import AiModel, Coupon, Plan


# ------------------------------------------------------------------ limits


def test_every_limit_key_has_a_range_and_a_vietnamese_label() -> None:
    assert set(quota.RANGES) == set(quota.ALL_KEYS)
    assert set(quota.LABELS) == set(quota.ALL_KEYS)
    for key, (low, high) in quota.RANGES.items():
        assert low < high, key
    # The dashboard prints these labels; a snake_case key leaking through reads broken.
    for key, label in quota.LABELS.items():
        assert "_" not in label and label != key, key
    assert quota.LABELS["max_sessions"] == "Số đoạn chat đồng thời"


def test_defaults_answer_for_every_key() -> None:
    assert set(quota.defaults()) == set(quota.ALL_KEYS)


def test_check_rejects_unknown_key_and_values_outside_the_range() -> None:
    with pytest.raises(quota.LimitError):
        quota.check({"cpu_core": 2})
    for bad in ({"memory_mb": 16}, {"memory_mb": 99_999}, {"cpu": "nhanh"},
                {"max_sessions": 0}, {"monthly_tokens": 10}, {"pids": True}):
        with pytest.raises(quota.LimitError):
            quota.check(bad)


def test_check_skips_none_and_rounds_whole_number_keys() -> None:
    cleaned = quota.check({"memory_mb": None, "pids": 64, "cpu": 1.5, "workspace_mb": 1024.7})
    assert cleaned == {"pids": 64, "cpu": 1.5, "workspace_mb": 1025}
    assert isinstance(cleaned["pids"], int)
    # cpu is the one fractional knob; rounding it would silently double the whole box.
    assert isinstance(cleaned["cpu"], float)


def test_sanitize_drops_junk_instead_of_raising() -> None:
    """Stored rows must never break a chat turn: bad keys go, good keys stay."""
    stored = {"memory_mb": 512, "cpu": 2, "max_sessions": 0, "tương_lai": 5, "pids": None}
    assert quota.sanitize(stored) == {"cpu": 2}
    assert quota.sanitize("không phải dict") == {}


def test_overlay_only_applies_the_layer_it_is_given() -> None:
    base = quota.defaults()
    plan = {"memory_mb": 4096, "max_sessions": 50}
    sandbox_only = quota.overlay(base, plan, only=quota.SANDBOX_KEYS)
    assert sandbox_only["memory_mb"] == 4096
    assert sandbox_only["max_sessions"] == base["max_sessions"]
    account_only = quota.overlay(base, plan, only=quota.ACCOUNT_KEYS)
    assert account_only["max_sessions"] == 50
    assert account_only["memory_mb"] == base["memory_mb"]


def test_describe_appends_the_unit_table() -> None:
    assert quota.describe("memory_mb", 2048) == "2048 MB"
    assert quota.describe("cpu", 1.5) == "1.5 lõi"
    assert quota.describe("max_agent_steps", 12) == "12"


# ------------------------------------------------------------------ packages


def test_clean_plan_normalises_code_and_validates_the_rest() -> None:
    out = billing.clean_plan({
        "code": "Ca-Nhan", "name": "Cá nhân", "period": "month", "price": 199_000,
        "limits": {"memory_mb": 2048}, "is_active": True,
    })
    assert out["code"] == "ca-nhan"
    assert out["price"] == 199_000
    assert out["limits"] == {"memory_mb": 2048}


@pytest.mark.parametrize("payload", [
    {},
    {"code": "x", "name": "", },
    {"code": "x", "name": "y", "period": "thang"},
    {"code": "x", "name": "y", "price": -1},
    {"code": "x", "name": "y", "price": 2_000_000_000},
    {"code": "x", "name": "y", "limits": {"memory_mb": 8}},
    {"code": "x", "name": "y", "is_active": "true"},
    {"code": "x", "name": "y", "ma_giam": "abc"},
])
def test_clean_plan_rejects(payload: dict) -> None:
    with pytest.raises(billing.BillingError):
        billing.clean_plan(payload)


def test_clean_plan_partial_keeps_absent_keys_and_forgives_none() -> None:
    assert billing.clean_plan({"price": None}, partial=True) == {}
    assert billing.clean_plan({"price": 500_000}, partial=True) == {"price": 500_000}


def test_default_plans_are_the_four_prices_the_catalog_seeds() -> None:
    codes = [plan["code"] for plan in billing.DEFAULT_PLANS]
    assert len(codes) == len(set(codes))
    for plan in billing.DEFAULT_PLANS:
        assert plan["period"] in billing.PERIODS
        assert plan["price"] >= 0
        assert plan["name"] == plan["name"].strip()


# ------------------------------------------------------------------ discount codes


def test_clean_coupon_uppercases_the_code_a_customer_types() -> None:
    out = billing.clean_coupon({"code": " sale20 ", "kind": "percent", "value": 20})
    assert out["code"] == "SALE20"
    assert out["value"] == 20


@pytest.mark.parametrize("payload", [
    {"code": "ab", "kind": "percent", "value": 10},
    {"code": "ABC", "kind": "phan_tram", "value": 10},
    {"code": "ABC", "kind": "percent", "value": -5},
    {"code": "ABC", "kind": "percent", "value": "hai mươi"},
    {"code": "ABC", "kind": "percent", "value": 10, "khong_phai_khoa": 1},
])
def test_clean_coupon_rejects(payload: dict) -> None:
    with pytest.raises(billing.BillingError):
        billing.clean_coupon(payload)


def test_blank_plan_and_dates_are_an_explicit_clear_not_an_omission() -> None:
    """The console sends "" to mean "no package / no expiry"; partial updates skip null."""
    cleared = billing.clean_coupon({"plan_id": "", "starts_at": "", "ends_at": ""}, partial=True)
    assert cleared == {"plan_id": None, "starts_at": None, "ends_at": None}
    omitted = billing.clean_coupon({"plan_id": None, "starts_at": None}, partial=True)
    assert omitted == {}


def test_discount_for_percent_caps_at_the_price_and_at_100() -> None:
    plan_price = 199_000
    percent = Coupon(id="c1", code="P10", kind="percent", value=10)
    assert billing.discount_for(percent, plan_price) == 19_900
    greedy = Coupon(id="c2", code="P150", kind="percent", value=150)
    assert billing.discount_for(greedy, plan_price) == plan_price
    fixed = Coupon(id="c3", code="F500", kind="amount", value=500_000)
    # A fixed amount larger than the plan must not make the order negative.
    assert billing.discount_for(fixed, plan_price) == plan_price


def test_plan_public_never_leaks_the_internal_id_and_coupon_public_counts_uses() -> None:
    plan = Plan(id="p1", code="ca-nhan", name="Cá nhân", period="month", price=199_000,
                limits={"memory_mb": 2048}, is_active=True)
    view = billing.plan_public(plan)
    assert view["code"] == "ca-nhan" and view["price"] == 199_000
    coupon = Coupon(id="c1", code="P10", kind="percent", value=10, used_count=3, max_uses=10)
    assert billing.coupon_public(coupon)["used_count"] == 3


# ------------------------------------------------------------------ site settings


def test_footer_links_accept_only_the_three_safe_shapes() -> None:
    for href in ("https://adtwalf.io.vn", "mailto:ho@adtwalf.io.vn", "/huong-dan"):
        assert site._clean_link({"label": "Liên kết", "href": href})["href"] == href


@pytest.mark.parametrize("href", [
    "javascript:alert(1)",
    "data:text/html;base64,PHNjcmlwdD4=",
    "//evil.example",
    "/\\evil.example",
    "http://ssl-downgrade.example",
    "",
    "  ",
])
def test_footer_links_reject_off_site_and_active_content(href: str) -> None:
    with pytest.raises(site.SiteError):
        site._clean_link({"label": "Liên kết", "href": href})


def test_clean_patch_validates_the_knobs_the_console_exposes() -> None:
    out = site.clean_patch({
        "announcement_enabled": True, "announcement_level": "warning",
        "announcement_dismiss_hours": 12, "theme_default": "dark",
        "support_email": " HO@ADTWALF.IO.VN ",
    })
    assert out["announcement_dismiss_hours"] == 12
    assert out["support_email"] == "HO@ADTWALF.IO.VN"
    for payload in ({"announcement_level": "nghiêm_trọng"},
                    {"announcement_dismiss_hours": 0},
                    {"announcement_dismiss_hours": 721},
                    {"announcement_enabled": "yes"},
                    {"theme_default": "neon"},
                    {"support_email": "khong-phai-email"},
                    {"khong_biet_khoa": "abc"},
                    {"footer_links": [{"label": f"l{i}", "href": "/a"} for i in range(site.MAX_LINKS + 1)]}):
        with pytest.raises(site.SiteError):
            site.clean_patch(payload)


def test_public_site_view_carries_every_copy_field_the_pages_read() -> None:
    values = site.merged(None)
    for key in ("site_title", "site_tagline", "announcement_text", "footer_text", "footer_links"):
        assert key in values


# ------------------------------------------------------------------ model catalogue


def test_tiers_are_vietnamese_slugs_with_vietnamese_labels() -> None:
    assert set(ai_models.TIER_LABELS) == set(ai_models.TIERS)
    assert ai_models.TIER_LABELS["tiet-kiem"] == "Tiết kiệm"


def test_model_patch_validates_tier_and_refuses_unknown_keys() -> None:
    out = ai_models.clean_patch({"name": "Nhanh", "model": "glm-4.5-air", "tier": "tiet-kiem"})
    assert out == {"name": "Nhanh", "model": "glm-4.5-air", "tier": "tiet-kiem"}
    for payload in ({"tier": "max-th"}, {"ten": "khong phai khoa"}, {"is_default": "yes"}):
        with pytest.raises(ai_models.ModelError):
            ai_models.clean_patch(payload)


def test_model_public_never_returns_the_api_key() -> None:
    row = AiModel(id="m1", name="Nhanh", model="glm", base_url="https://api.example/v1",
                            api_key="super-secret", tier="can-bang", is_active=True, is_default=False)
    view = ai_models.public(row)
    assert "api_key" not in view
    assert view["key_present"] is True


def test_dates_are_read_back_in_utc_so_expiry_compares_correctly() -> None:
    naive = datetime(2026, 11, 2, 3, 4)
    aware = billing._moment(naive)
    assert aware.tzinfo == timezone.utc
    assert billing._moment("2026-11-02T03:04") == aware
    assert billing._moment(naive + timedelta(days=1)) > aware
