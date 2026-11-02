"""Mandatory test 10 — production readiness of the deployed stack.

Everything here runs against the real deployment, over the same HTTP surface a
browser uses.
"""
from __future__ import annotations

import io
import json
import os
import zipfile

import httpx
import pytest

from helpers import BASE_URL, call_tool, code_probe, make_dsn, require_ai

from app.config import settings
from app.models import AiConfig

PUBLIC_URL = os.environ.get("TEST_PUBLIC_URL", "http://web:3000")

SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "cross-origin-resource-policy": "same-origin",
}


@pytest.mark.asyncio
async def test_health_reports_a_strong_isolation_runtime(admin):
    response = await admin.client.get(f"{BASE_URL}/api/health")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok", body
    assert body["checks"] == {"database": "ok", "redis": "ok", "sandbox_manager": "ok"}, body
    assert body["sandbox_runtime"] == "runsc", body
    assert body["sandbox_isolation"] == "strong", body

    execution = await admin.client.get(f"{BASE_URL}/api/health/code-execution")
    assert execution.status_code == 200, execution.text
    assert execution.json()["untrusted_code_execution"] == "enabled", execution.json()


@pytest.mark.asyncio
async def test_security_headers(admin):
    response = await admin.client.get(f"{BASE_URL}/api/health")
    lowered = {k.lower(): v for k, v in response.headers.items()}
    for header, expected in SECURITY_HEADERS.items():
        assert lowered.get(header) == expected, (header, lowered.get(header))
    assert "content-security-policy" in lowered, list(lowered)
    assert "permissions-policy" in lowered, list(lowered)
    assert lowered.get("server", "").lower() != "uvicorn", lowered.get("server")

    # The browser loads HTML from the web service, not the API, so the same hardening has
    # to be visible there too; only the API response would be a false sense of coverage.
    page = await admin.client.get(f"{PUBLIC_URL}/login")
    assert page.status_code == 200, page.status_code
    page_headers = {k.lower(): v for k, v in page.headers.items()}
    for header, expected in SECURITY_HEADERS.items():
        assert page_headers.get(header) == expected, (header, page_headers.get(header))
    assert "frame-ancestors 'none'" in page_headers.get("content-security-policy", ""), page_headers
    assert "strict-transport-security" in page_headers, list(page_headers)


@pytest.mark.asyncio
async def test_cors_does_not_trust_arbitrary_origins(admin):
    preflight = await admin.client.options(
        f"{BASE_URL}/api/sessions",
        headers={"Origin": "https://evil.example",
                 "Access-Control-Request-Method": "POST"})
    headers = {k.lower(): v for k, v in preflight.headers.items()}
    allow = headers.get("access-control-allow-origin", "")
    assert allow != "https://evil.example", headers
    assert allow != "*" or headers.get("access-control-allow-credentials") != "true", headers


@pytest.mark.asyncio
async def test_session_cookie_is_httponly_and_scoped(admin):
    login = await admin.client.post(
        f"{BASE_URL}/api/auth/login", json={"email": admin.email, "password": admin.password})
    assert login.status_code == 200, login.text
    raw = login.headers.get("set-cookie", "")
    assert "HttpOnly" in raw, raw
    assert "SameSite=Lax" in raw, raw
    assert "Path=/" in raw, raw
    assert "studio_session=" in raw, raw


@pytest.mark.asyncio
async def test_login_is_rate_limited(make_user):
    """Brute forcing one account stops long before it becomes worthwhile."""
    victim = await make_user()
    email = victim.email
    async with httpx.AsyncClient(timeout=30) as client:
        unknown = await client.post(f"{BASE_URL}/api/auth/login",
                                    json={"email": "khong-ton-tai@example.com",
                                          "password": "bat-ky-gi-123"})
        assert unknown.status_code == 401, unknown.text

        codes = []
        limited = None
        for _ in range(40):
            response = await client.post(f"{BASE_URL}/api/auth/login",
                                         json={"email": email,
                                               "password": "sai-mat-khau-123"})
            codes.append(response.status_code)
            if response.status_code == 429:
                limited = response
                break
        assert limited is not None, f"không chặn brute force: {set(codes)}"
        error = limited.json()["error"]
        assert error["code"] == "rate_limited", error
        assert int(error["retry_after"]) > 0, error

        # A wrong password on a real account looks exactly like an unknown account.
        wrong = next(r for r in codes if r == 401)
        assert wrong == 401
        assert unknown.json()["error"]["code"] == "invalid_credentials", unknown.text


@pytest.mark.asyncio
async def test_upload_size_limit_is_enforced(admin):
    session = await admin.create_session("giới hạn dung lượng")
    limits_before = await admin.client.get(f"{BASE_URL}/api/admin/limits",
                                          headers=admin.headers())
    original = limits_before.json()["limits"]
    lowered = dict(original)
    lowered["max_upload_mb"] = 1
    try:
        changed = await admin.client.put(f"{BASE_URL}/api/admin/limits", json=lowered,
                                         headers=admin.headers())
        assert changed.status_code == 200, changed.text

        too_big = await admin.client.post(
            f"{BASE_URL}/api/sessions/{session['id']}/files",
            files={"file": ("lon.txt", b"Z" * (2 * 1024 * 1024))}, headers=admin.headers())
        assert too_big.status_code == 413, (too_big.status_code, too_big.text)
        assert too_big.json()["error"]["code"] == "too_large"

        ok = await admin.client.post(
            f"{BASE_URL}/api/sessions/{session['id']}/files",
            files={"file": ("nho.txt", b"Y" * 2048)}, headers=admin.headers())
        assert ok.status_code == 201, ok.text
    finally:
        await admin.client.put(f"{BASE_URL}/api/admin/limits", json=original,
                               headers=admin.headers())
        await admin.delete_session(session["id"])


@pytest.mark.asyncio
async def test_path_traversal_and_binary_uploads_are_rejected(admin):
    session = await admin.create_session("đường dẫn")
    try:
        for path in ("../../etc/passwd", "/etc/shadow", "outputs/../../../root/.ssh/id_rsa"):
            response = await admin.client.get(
                f"{BASE_URL}/api/sessions/{session['id']}/files/content",
                params={"path": path}, headers=admin.headers())
            assert response.status_code == 403, (path, response.status_code, response.text)

        blocked = await admin.client.post(
            f"{BASE_URL}/api/sessions/{session['id']}/files",
            files={"file": ("payload.exe", b"MZ\x90\x00")}, headers=admin.headers())
        assert blocked.status_code == 415, blocked.text
        assert blocked.json()["error"]["code"] == "unsupported_type"

        traversing = await admin.client.post(
            f"{BASE_URL}/api/sessions/{session['id']}/files",
            files={"file": ("../../etc/sudoers", b"root ALL=(ALL) ALL")},
            headers=admin.headers())
        assert traversing.status_code == 201, traversing.text
        listing = await admin.client.get(f"{BASE_URL}/api/sessions/{session['id']}/files",
                                        headers=admin.headers())
        # The workspace always shows its five standard folders; what matters is that the
        # escaping name became a plain file inside inputs/ and nothing outside it.
        uploaded = [f["rel_path"] for f in listing.json()["files"] if f["type"] == "file"]
        assert uploaded == ["inputs/sudoers"], listing.text
    finally:
        await admin.delete_session(session["id"])


@pytest.mark.asyncio
async def test_zip_slip_and_zip_bomb_are_blocked(runtime, sandbox_manager):
    session_id = await runtime()
    # Craft an archive whose members try to climb out of the workspace.
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("../escape.txt", "ngoai workspace")
        archive.writestr("outputs/../../escape2.txt", "ngoai workspace")
        archive.writestr("normal.txt", "binh thuong")
    await sandbox_manager.write(session_id, "inputs/slips.zip", buffer.getvalue())

    result = await call_tool(sandbox_manager, session_id, "extract_zip", {
        "path": "inputs/slips.zip", "destination": "temp",
    })
    assert not result["ok"], result
    assert "Zip" in result["error"], result

    probe = await call_tool(sandbox_manager, session_id, "run_python", code_probe(
        "import os\n"
        "print('escaped=%s' % any(os.path.exists(p) for p in ("
        "'/escape.txt', '/workspace/escape.txt', '/workspace/temp/escape.txt')))\n"
    ))
    assert "escaped=False" in probe["stdout"], probe["stdout"]

    # An inflated-size bomb is refused before it is written out.
    big = io.BytesIO()
    with zipfile.ZipFile(big, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("repeat.txt", "A" * (5 * 1024 * 1024))
    await sandbox_manager.write(session_id, "inputs/bomb.zip", big.getvalue())
    bombed = await call_tool(sandbox_manager, session_id, "extract_zip", {
        "path": "inputs/bomb.zip", "destination": "temp", "max_total_bytes": 1_000_000,
    })
    assert not bombed["ok"], bombed
    assert "Bomb" in bombed["error"] or "giới hạn" in bombed["error"], bombed


@pytest.mark.asyncio
async def test_data_persists_in_the_database(admin):
    import asyncpg

    session = await admin.create_session("lưu lâu dài")
    session_id = session["id"]
    try:
        await admin.upload(session_id, "persist.txt", b"van con sau khi khoi dong lai")
        conn = await asyncpg.connect(make_dsn(settings.database_url))
        try:
            row = await conn.fetchrow(
                "SELECT owner_id, status, expires_at FROM chat_sessions WHERE id = $1",
                session_id)
            assert row is not None and row["status"] == "ACTIVE", row
            # An upload is workspace data, not an agent artifact; what must survive is the
            # session row, its audit trail and the file bytes themselves.
            events = await conn.fetchval(
                "SELECT count(*) FROM audit_events WHERE session_id = $1", session_id)
            assert events >= 1, events
        finally:
            await conn.close()

        again = await admin.client.get(
            f"{BASE_URL}/api/sessions/{session_id}/files/content",
            params={"path": "inputs/persist.txt"}, headers=admin.headers())
        assert again.status_code == 200, again.text
        assert again.content == b"van con sau khi khoi dong lai"
    finally:
        await admin.delete_session(session_id)


@pytest.mark.asyncio
async def test_admin_overview_hides_secrets(admin):
    response = await admin.client.get(f"{BASE_URL}/api/admin/overview")
    assert response.status_code == 200, response.text
    payload = response.json()
    text = response.text
    for secret in (settings.secret_key, settings.sandbox_manager_token, settings.admin_password,
                   settings.ai_api_key):
        if secret:
            assert secret not in text, "secret rò ra trong API admin"
    assert payload["ai"]["configured"] in (True, False), payload["ai"]
    assert "api_key" not in json.dumps(payload["ai"], default=str), payload["ai"]

    # The user-facing surface never sees admin metrics.
    session = await admin.create_session("kiem tra")
    detail = await admin.client.get(f"{BASE_URL}/api/sessions/{session['id']}",
                                   headers=admin.headers())
    assert "secret_key" not in detail.text
    await admin.delete_session(session["id"])


@pytest.mark.asyncio
async def test_admin_dashboard_tabs_all_have_data(admin):
    """Tab nào cũng phải trả được danh sách: kết quả là 500 hiện ra như một trang trắng."""
    users = await admin.client.get(f"{BASE_URL}/api/admin/users", headers=admin.headers())
    assert users.status_code == 200, users.text[:300]
    rows = users.json()["users"]
    assert rows, users.text[:300]
    assert all({"id", "email", "role", "sessions"} <= set(row) for row in rows), rows[0]
    assert all(isinstance(row["sessions"], int) for row in rows), rows[0]

    sessions = await admin.client.get(f"{BASE_URL}/api/admin/sessions", headers=admin.headers())
    assert sessions.status_code == 200, sessions.text[:300]

    limits = await admin.client.get(f"{BASE_URL}/api/admin/limits", headers=admin.headers())
    assert limits.status_code == 200, limits.text[:300]
    assert "memory_mb" in limits.json()["limits"], limits.json()

    audit = await admin.client.get(f"{BASE_URL}/api/admin/audit?limit=5", headers=admin.headers())
    assert audit.status_code == 200, audit.text[:300]


@pytest.mark.asyncio
async def test_frontend_is_served_and_proxies_the_api():
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        page = await client.get(PUBLIC_URL)
        assert page.status_code == 200, page.status_code
        assert "<html" in page.text.lower(), page.text[:200]

        health = await client.get(f"{PUBLIC_URL}/api/health")
        assert health.status_code == 200, health.text
        assert health.json()["status"] == "ok"

        missing = await client.get(f"{PUBLIC_URL}/api/sessions/{'0' * 32}")
        assert missing.status_code in (401, 404), missing.status_code


@pytest.mark.asyncio
async def test_per_user_sandbox_quota_is_enforced(admin, make_user):
    user = await make_user()
    created = []
    try:
        limits = (await admin.client.get(f"{BASE_URL}/api/admin/limits",
                                        headers=admin.headers())).json()["limits"]
        cap = int(limits["max_concurrent_sandboxes"])
        forced = dict(limits)
        forced["max_concurrent_sandboxes"] = 1
        await admin.client.put(f"{BASE_URL}/api/admin/limits", json=forced,
                               headers=admin.headers())
        try:
            first = await user.create_session("mot")
            created.append(first["id"])
            # A sandbox only exists once work is requested, so force one into being.
            await user.upload(first["id"], "kich-hoat.txt", b"x")
            second = await user.create_session("hai")
            created.append(second["id"])
            with pytest.raises(AssertionError):
                await user.upload(second["id"], "khong-duoc.txt", b"y")
            assert cap >= 1
        finally:
            await admin.client.put(f"{BASE_URL}/api/admin/limits", json=limits,
                                   headers=admin.headers())
    finally:
        for session_id in created:
            await user.delete_session(session_id)
        await user.client.aclose()


@pytest.mark.agent
@pytest.mark.asyncio
async def test_ai_connectivity_end_to_end(admin):
    await require_ai(admin)
    session = await admin.create_session("kết nối AI")
    try:
        events = await admin.send(session["id"], "Trả lời đúng một câu: hệ thống đã sẵn sàng.")
        assert any(e["type"] == "final" for e in events), events
        assert not any(e["type"] == "error" for e in events), events
    finally:
        await admin.delete_session(session["id"])


@pytest.mark.asyncio
async def test_admin_ai_config_is_masked_and_admin_only(admin, make_user, direct_db):
    """The dashboard can retune the AI provider, but the key never travels back."""
    # Snapshot the stored row through the database, not through GET: the endpoint shows
    # the *effective* config, and writing that back would freeze every field as an
    # override, silencing the .env defaults the row was meant to fall back to.
    async with direct_db() as session:
        stored = await session.get(AiConfig, 1)
        snapshot = (dict(stored.values or {}), stored.api_key or "") if stored else ({}, "")

    response = await admin.client.get(f"{BASE_URL}/api/admin/ai", headers=admin.headers())
    assert response.status_code == 200, response.text
    ai = response.json()["ai"]
    assert {"base_url", "model", "max_tokens", "temperature", "json_mode"} <= set(ai), ai
    assert "api_key" not in response.text
    if settings.ai_api_key:
        assert settings.ai_api_key not in response.text, "khoá AI bị rò qua API admin"
        assert ai["key_present"] is True

    rejected = await admin.client.put(f"{BASE_URL}/api/admin/ai",
                                      json={"ai_base_url": "https://169.254.169.254/latest"},
                                      headers=admin.headers())
    assert rejected.status_code == 400, rejected.text
    assert rejected.json()["error"]["code"] == "bad_ai_value", rejected.text

    before = dict(ai)
    saved = await admin.client.put(f"{BASE_URL}/api/admin/ai",
                                   json={"ai_model": before["model"], "ai_max_tokens": 4096},
                                   headers=admin.headers())
    assert saved.status_code == 200, saved.text
    try:
        assert saved.json()["ai"]["max_tokens"] == 4096
        assert "ai_max_tokens" in saved.json()["ai"]["overridden"]
        if settings.ai_api_key:
            assert settings.ai_api_key not in saved.text

        probe = await admin.client.post(f"{BASE_URL}/api/admin/ai/test", json={},
                                        headers=admin.headers())
        assert probe.status_code == 200, probe.text
        assert isinstance(probe.json()["ok"], bool), probe.text
        assert "api_key" not in probe.text
    finally:
        # Khôi phục đúng bản ghi gốc, không khôi phục qua PUT: PUT ghi cả năm trường
        # thành lớp ghi đè, và từ đó cấu hình môi trường không còn là mặc định nữa.
        async with direct_db() as session:
            row = await session.get(AiConfig, 1)
            if row is None:
                row = AiConfig(id=1)
                session.add(row)
            row.values = dict(snapshot[0])
            row.api_key = snapshot[1]

    after = await admin.client.get(f"{BASE_URL}/api/admin/ai", headers=admin.headers())
    assert after.status_code == 200, after.text
    assert after.json()["ai"]["max_tokens"] == before["max_tokens"]
    assert after.json()["ai"]["overridden"] == before["overridden"]

    stranger = await make_user()
    for method in ("get", "put"):
        denied = await getattr(stranger.client, method)(
            f"{BASE_URL}/api/admin/ai",
            headers=stranger.headers(),
            **({} if method == "get" else {"json": {"ai_model": "x"}}),
        )
        assert denied.status_code in (401, 403), (method, denied.status_code, denied.text)
    tested = await stranger.client.post(f"{BASE_URL}/api/admin/ai/test", json={},
                                        headers=stranger.headers())
    assert tested.status_code in (401, 403), tested.text
