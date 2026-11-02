"""Mandatory test 7 — session expiry after the TTL, including cleanup by the
background scheduler and removal of orphaned sandboxes.

The TTL is shortened by writing ``expires_at`` straight in the database, which is
what the requirement asks for ("TTL đã được rút ngắn") without waiting 24 hours.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import asyncpg
import pytest

from helpers import BASE_URL, EXPIRED_MESSAGE, make_dsn, workspace_exists

from app.config import settings


async def _connection() -> asyncpg.Connection:
    return await asyncpg.connect(make_dsn(settings.database_url))


async def _expire_now(session_id: str) -> None:
    conn = await _connection()
    try:
        await conn.execute(
            "UPDATE chat_sessions SET expires_at = $1 WHERE id = $2",
            datetime.now(timezone.utc) - timedelta(seconds=5), session_id,
        )
    finally:
        await conn.close()


async def _status_of(session_id: str) -> str:
    conn = await _connection()
    try:
        row = await conn.fetchrow("SELECT status FROM chat_sessions WHERE id = $1", session_id)
        return "" if row is None else row["status"]
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_expired_session_is_refused_by_every_endpoint(admin, sandbox_manager,
                                                            workspaces_root):
    session = await admin.create_session("hết hạn")
    session_id = session["id"]
    try:
        await admin.upload(session_id, "input.txt", b"du lieu dau vao")
        token = await admin.client.get(
            f"{BASE_URL}/api/sessions/{session_id}/download-token",
            params={"path": "inputs/input.txt"}, headers=admin.headers())
        assert token.status_code == 200, token.text
        download_url = token.json()["url"]

        await _expire_now(session_id)

        checks = {
            "GET /api/sessions/{id}": await admin.client.get(
                f"{BASE_URL}/api/sessions/{session_id}", headers=admin.headers()),
            "GET /api/sessions/{id}/files": await admin.client.get(
                f"{BASE_URL}/api/sessions/{session_id}/files", headers=admin.headers()),
            "GET /api/sessions/{id}/files/content": await admin.client.get(
                f"{BASE_URL}/api/sessions/{session_id}/files/content",
                params={"path": "inputs/input.txt"}, headers=admin.headers()),
            "GET /api/sessions/{id}/sandbox": await admin.client.get(
                f"{BASE_URL}/api/sessions/{session_id}/sandbox", headers=admin.headers()),
            "GET /api/sessions/{id}/download-token": await admin.client.get(
                f"{BASE_URL}/api/sessions/{session_id}/download-token",
                params={"path": "inputs/input.txt"}, headers=admin.headers()),
        }
        for name, response in checks.items():
            assert response.status_code == 410, (name, response.status_code, response.text)
            body = response.json()["error"]
            assert body["code"] == "session_expired", (name, body)
            assert body["message"] == EXPIRED_MESSAGE, (name, body)

        # A new turn is refused with the same message.
        chat = await admin.client.post(
            f"{BASE_URL}/api/sessions/{session_id}/messages",
            json={"content": "tiếp tục nhé"}, headers=admin.headers())
        assert chat.status_code == 410, chat.text
        assert chat.json()["error"]["message"] == EXPIRED_MESSAGE

        # Stop stays available so a stuck run can always be killed, but it must not
        # bring the session back to ACTIVE.
        stopped = await admin.client.post(
            f"{BASE_URL}/api/sessions/{session_id}/stop", headers=admin.headers())
        assert stopped.status_code in (200, 410), stopped.text
        assert await _status_of(session_id) != "ACTIVE"

        # Upload into an expired session is refused as well.
        upload = await admin.client.post(
            f"{BASE_URL}/api/sessions/{session_id}/files",
            files={"file": ("x.txt", b"x")}, headers=admin.headers())
        assert upload.status_code == 410, upload.text

        # A download link dies with its session even though its signature is valid.
        dead = await admin.client.get(f"{BASE_URL}{download_url}")
        assert dead.status_code in (410, 404), dead.text
    finally:
        await admin.delete_session(session_id)


@pytest.mark.asyncio
async def test_cleanup_worker_destroys_the_sandbox(admin, sandbox_manager, workspaces_root):
    """The scheduler runs at least every minute and performs the full teardown."""
    session = await admin.create_session("dọn dẹp tự động")
    session_id = session["id"]
    await admin.upload(session_id, "rac.txt", b"xoa toi")
    assert workspace_exists(workspaces_root, session_id)
    await _expire_now(session_id)

    deadline = asyncio.get_running_loop().time() + 150
    state = ""
    while asyncio.get_running_loop().time() < deadline:
        state = await _status_of(session_id)
        if state in ("EXPIRED", "DELETED"):
            break
        await asyncio.sleep(3)
    assert state in ("EXPIRED", "DELETED"), f"scheduler không đóng phiên, trạng thái={state}"

    stats = await sandbox_manager.stats(session_id)
    assert stats["state"] == "none", f"container vẫn còn: {stats}"
    assert not workspace_exists(workspaces_root, session_id), "workspace chưa bị xoá"

    # History, artifacts and tool transcripts are erased with the session.
    conn = await _connection()
    try:
        for table in ("messages", "artifacts", "tool_runs"):
            count = await conn.fetchval(f"SELECT count(*) FROM {table} WHERE session_id = $1",
                                       session_id)
            assert count == 0, f"{table} còn {count} bản ghi sau khi phiên bị xoá"
    finally:
        await conn.close()

    listing = await admin.client.get(f"{BASE_URL}/api/sessions/{session_id}",
                                     headers=admin.headers())
    assert listing.status_code == 410, listing.text
    assert listing.json()["error"]["message"] == EXPIRED_MESSAGE


@pytest.mark.asyncio
async def test_orphan_sandbox_is_collected(runtime, sandbox_manager, workspaces_root):
    """A sandbox with no live session row must not outlive the GC pass."""
    session_id = await runtime()
    assert workspace_exists(workspaces_root, session_id)
    deadline = asyncio.get_running_loop().time() + 150
    while asyncio.get_running_loop().time() < deadline:
        if not workspace_exists(workspaces_root, session_id):
            break
        await asyncio.sleep(3)
    assert not workspace_exists(workspaces_root, session_id), "orphan không bị dọn"
    stats = await sandbox_manager.stats(session_id)
    assert stats["state"] == "none", stats


@pytest.mark.asyncio
async def test_ttl_is_not_extended_by_activity(admin):
    """Usage must never push the expiry time further away."""
    session = await admin.create_session("ttl co dinh")
    session_id = session["id"]
    try:
        before = (await admin.client.get(f"{BASE_URL}/api/sessions/{session_id}",
                                        headers=admin.headers())).json()["session"]["expires_at"]
        await admin.upload(session_id, "touch.txt", b"activity")
        after = (await admin.client.get(f"{BASE_URL}/api/sessions/{session_id}",
                                        headers=admin.headers())).json()["session"]["expires_at"]
        assert before == after, (before, after)
    finally:
        await admin.delete_session(session_id)
