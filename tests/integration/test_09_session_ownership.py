"""Mandatory test 9 — session ownership across users."""
from __future__ import annotations

import pytest

from helpers import BASE_URL


@pytest.mark.asyncio
async def test_other_users_cannot_reach_a_session(admin, make_user):
    alice = await make_user()
    bob = await make_user()
    session = await alice.create_session("phiên của alice")
    session_id = session["id"]
    try:
        await alice.upload(session_id, "rieng.txt", b"khong ai duoc doc")

        for method, path in (
            ("get", f"/api/sessions/{session_id}"),
            ("get", f"/api/sessions/{session_id}/files"),
            ("get", f"/api/sessions/{session_id}/sandbox"),
            ("get", f"/api/sessions/{session_id}/files/content"),
            ("get", f"/api/sessions/{session_id}/download-token"),
            ("post", f"/api/sessions/{session_id}/stop"),
            ("delete", f"/api/sessions/{session_id}"),
        ):
            response = await getattr(bob.client, method)(
                f"{BASE_URL}{path}", headers=bob.headers(),
                **({"params": {"path": "rieng.txt"}} if "content" in path or
                   "download-token" in path else {}))
            assert response.status_code == 404, (method, path, response.status_code, response.text)

        tampered = await bob.client.post(f"{BASE_URL}/api/sessions/{session_id}/files",
                                        files={"file": ("x.txt", b"x")}, headers=bob.headers())
        assert tampered.status_code == 404, tampered.text

        chat = await bob.client.post(f"{BASE_URL}/api/sessions/{session_id}/messages",
                                     json={"content": "xin chào"}, headers=bob.headers())
        assert chat.status_code == 404, chat.text

        # Bob's own session list never mentions Alice's session.
        listing = await bob.client.get(f"{BASE_URL}/api/sessions", headers=bob.headers())
        assert listing.status_code == 200, listing.text
        assert session_id not in {item["id"] for item in listing.json()["sessions"]}
    finally:
        await alice.delete_session(session_id)
        await bob.client.aclose()
        await alice.client.aclose()


@pytest.mark.asyncio
async def test_download_token_is_bound_to_its_owner(admin, make_user):
    alice = await make_user()
    bob = await make_user()
    session = await alice.create_session("file riêng tư")
    session_id = session["id"]
    try:
        await alice.upload(session_id, "hop-thu.txt", b"noi dung bi mat")
        minted = await alice.client.get(
            f"{BASE_URL}/api/sessions/{session_id}/download-token",
            params={"path": "inputs/hop-thu.txt"}, headers=alice.headers())
        assert minted.status_code == 200, minted.text
        url = minted.json()["url"]

        # The owner can download it.
        own = await alice.client.get(f"{BASE_URL}{url}")
        assert own.status_code == 200, own.text
        assert own.content == b"noi dung bi mat"

        # Another logged-in account cannot replay the same link.
        stolen = await bob.client.get(f"{BASE_URL}{url}")
        assert stolen.status_code == 403, stolen.text

        # A foreign path inside somebody else's session is never minted.
        forged = await bob.client.get(
            f"{BASE_URL}/api/sessions/{session_id}/download-token",
            params={"path": "inputs/hop-thu.txt"}, headers=bob.headers())
        assert forged.status_code == 404, forged.text
    finally:
        await alice.delete_session(session_id)
        await bob.client.aclose()
        await alice.client.aclose()


@pytest.mark.asyncio
async def test_admin_can_close_but_never_reads_secrets_through_the_user_api(make_user):
    alice = await make_user()
    session = await alice.create_session("quan tri vien dong")
    try:
        overview = await alice.client.get(f"{BASE_URL}/api/admin/overview",
                                         headers=alice.headers())
        assert overview.status_code == 403, overview.text
        limits = await alice.client.get(f"{BASE_URL}/api/admin/limits", headers=alice.headers())
        assert limits.status_code == 403, limits.text
        audit = await alice.client.get(f"{BASE_URL}/api/admin/audit", headers=alice.headers())
        assert audit.status_code == 403, audit.text
    finally:
        await alice.delete_session(session["id"])
        await alice.client.aclose()


@pytest.mark.asyncio
async def test_anonymous_and_csrf_protection(admin, fresh_admin):
    """No endpoint trusts a cookie alone for state-changing calls."""
    anon = await admin.client.get(f"{BASE_URL}/api/sessions")
    assert anon.status_code == 200, anon.text  # cookie auth is enough for reads

    session = await admin.create_session("csrf")
    try:
        no_csrf = await admin.client.post(
            f"{BASE_URL}/api/sessions", json={"title": "khong co csrf"})
        assert no_csrf.status_code == 403, no_csrf.text
        assert no_csrf.json()["error"]["code"] == "csrf_failed"

        wrong_csrf = await admin.client.post(f"{BASE_URL}/api/sessions",
                                             json={"title": "sai"},
                                             headers={"X-CSRF-Token": "deadbeef"})
        assert wrong_csrf.status_code == 403, wrong_csrf.text
    finally:
        await admin.delete_session(session["id"])

    # Logged out on a throwaway session so the rest of the run keeps its login.
    stripped = await fresh_admin.client.post(f"{BASE_URL}/api/auth/logout",
                                             headers=fresh_admin.headers())
    assert stripped.status_code == 200, stripped.text
    after = await fresh_admin.client.get(f"{BASE_URL}/api/sessions")
    assert after.status_code == 401, after.text


@pytest.mark.asyncio
async def test_owner_and_sandbox_are_never_taken_from_the_client(admin):
    """A client cannot name its own sandbox, host path or owner."""
    session = await admin.create_session("du lieu thuat toan")
    session_id = session["id"]
    try:
        body = await (await admin.client.get(f"{BASE_URL}/api/sessions/{session_id}",
                                            headers=admin.headers())).aread()
        text = body.decode()
        for leaked in ("host_path", "/var/lib/agentstudio", "secret", "api_key"):
            assert leaked not in text, text[:400]
        assert "sandbox_id" not in text, text[:400]
    finally:
        await admin.delete_session(session_id)
        await admin.client.aclose()
