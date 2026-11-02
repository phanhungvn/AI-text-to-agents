"""Shared fixtures for the Agent Studio test suite.

Unit tests import the application directly. Integration tests need:
  TEST_BASE_URL      backend URL reachable from the test container
  TEST_ADMIN_EMAIL / TEST_ADMIN_PASSWORD  an admin account
  SANDBOX_MANAGER_URL + SANDBOX_MANAGER_TOKEN for the runtime-level tests
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import settings
from app.sandbox.client import SandboxClient, SandboxError

BASE_URL = os.environ.get("TEST_BASE_URL", "http://backend:8000")
ADMIN_EMAIL = os.environ.get("TEST_ADMIN_EMAIL", settings.admin_email)
ADMIN_PASSWORD = os.environ.get("TEST_ADMIN_PASSWORD", settings.admin_password)


class Studio:
    """A logged-in API client: cookies plus the CSRF header the API demands."""

    def __init__(self, client: httpx.AsyncClient, csrf: str, email: str, password: str,
                 user: dict) -> None:
        self.client = client
        self.csrf = csrf
        self.email = email
        self.password = password
        self.user = user

    @property
    def id(self) -> str:
        return self.user["id"]

    def headers(self, **extra: str) -> dict[str, str]:
        return {"X-CSRF-Token": self.csrf, **extra}

    async def create_session(self, title: str = "test") -> dict:
        response = await self.client.post(f"{BASE_URL}/api/sessions",
                                         json={"title": title}, headers=self.headers())
        assert response.status_code == 201, response.text
        return response.json()["session"]

    async def send(self, session_id: str, content: str, timeout: float = 300.0) -> list[dict]:
        """Consume the SSE stream and return every parsed event."""
        events: list[dict] = []
        async with self.client.stream(
            "POST", f"{BASE_URL}/api/sessions/{session_id}/messages",
            json={"content": content}, headers=self.headers(Accept="text/event-stream"),
            timeout=timeout,
        ) as response:
            assert response.status_code == 200, (response.status_code, await response.aread())
            buffer = ""
            async for chunk in response.aiter_text():
                buffer += chunk
                while "\n\n" in buffer:
                    frame, buffer = buffer.split("\n\n", 1)
                    for line in frame.splitlines():
                        if line.startswith("data: "):
                            events.append(json.loads(line[6:]))
        return events

    async def upload(self, session_id: str, filename: str, data: bytes) -> dict:
        response = await self.client.post(
            f"{BASE_URL}/api/sessions/{session_id}/files",
            files={"file": (filename, data)},
            data={"filename": filename},
            headers=self.headers(),
        )
        assert response.status_code == 201, response.text
        return response.json()["file"]

    async def delete_session(self, session_id: str) -> httpx.Response:
        return await self.client.delete(f"{BASE_URL}/api/sessions/{session_id}",
                                       headers=self.headers())

    async def close(self) -> None:
        await self.client.aclose()


_SESSIONS: dict[str, dict[str, str]] = {}


@pytest.fixture(scope="session", autouse=True)
def _fresh_login_budget():
    """Open every run with an unspent login budget.

    The suite signs in as the same admin account, and the API throttles logins per
    account and IP on purpose. Leftover buckets from the previous run would make this
    run fail on bookkeeping instead of behaviour, so the harness clears its own budget.
    """
    import redis.asyncio as aioredis

    async def clear() -> None:
        client = aioredis.from_url(settings.redis_url, decode_responses=True)
        try:
            keys = [key async for key in client.scan_iter(match="rl:login|*")]
            if keys:
                await client.delete(*keys)
        except Exception:  # noqa: BLE001 - a window that cannot be cleared still expires alone
            pass
        await client.aclose()

    try:
        asyncio.run(clear())
    except Exception:  # noqa: BLE001 - the limiter expires on its own if redis is unreachable
        pass
    yield


@pytest.fixture(scope="session", autouse=True)
def _release_suite_sandboxes():
    """Sweep the suite account's own sessions when the run ends.

    A test can fail before it reaches its cleanup, and the container it had started
    then keeps holding one of the machine's global sandbox slots for a full 24 h TTL.
    The next run reports capacity_full on tests that never touched it. Only the suite's
    own account is swept, so a developer's real sessions are left alone.
    """
    yield

    async def sweep() -> None:
        studio = await login(ADMIN_EMAIL, ADMIN_PASSWORD)
        try:
            listed = await studio.client.get(f"{BASE_URL}/api/sessions")
            if listed.status_code == 200:
                for item in listed.json().get("sessions", []):
                    await studio.delete_session(item["id"])
        finally:
            await studio.close()

    try:
        asyncio.run(sweep())
    except Exception:  # noqa: BLE001 - the TTL worker still collects what we missed
        pass


async def _sign_in(client: httpx.AsyncClient, email: str, password: str) -> dict[str, str]:
    """Log in, waiting out one throttle window when the account is rate limited.

    Retrying inside the window only spends another slot, so the wait is the window's
    own remaining time rather than a fixed poll.
    """
    deadline = time.monotonic() + 420
    while True:
        response = await client.post(f"{BASE_URL}/api/auth/login",
                                     json={"email": email, "password": password})
        if response.status_code != 429:
            break
        retry_after = int(response.json()["error"].get("retry_after", 0) or 0)
        if time.monotonic() + retry_after + 2 > deadline:
            break
        print(f"đăng nhập {email} bị chặn tạm thời, chờ hết cửa sổ giới hạn", flush=True)
        await asyncio.sleep(retry_after + 2)
    if response.status_code != 200:
        await client.aclose()
        raise AssertionError(f"login failed for {email}: {response.status_code} {response.text}")
    return dict(response.cookies)


async def login(email: str, password: str, *, fresh: bool = False) -> Studio:
    """Return an authenticated client.

    The API throttles logins per account, so an account already signed in during this
    run gets its cookies replayed into a new client instead of signing in again.
    Tests that must observe a real sign-in (throttling, revocation) pass fresh=True.
    """
    client = httpx.AsyncClient(timeout=60, follow_redirects=False)
    cached = None if fresh else _SESSIONS.get(email)
    if cached is None:
        cached = await _sign_in(client, email, password)
        _SESSIONS[email] = cached
    else:
        for name, value in cached.items():
            client.cookies.set(name, value)
    me = await client.get(f"{BASE_URL}/api/auth/me")
    if me.status_code == 401 and not fresh:
        # Another test revoked this cached token; sign in again instead of failing
        # every later test that shares the account.
        cached = await _sign_in(client, email, password)
        _SESSIONS[email] = cached
        me = await client.get(f"{BASE_URL}/api/auth/me")
    assert me.status_code == 200, me.text
    body = me.json()
    return Studio(client, body["csrf_token"], email, password, body["user"])


@pytest.fixture(scope="session")
def admin_email() -> str:
    return ADMIN_EMAIL


@pytest.fixture(scope="session")
def admin_password() -> str:
    return ADMIN_PASSWORD


@pytest.fixture
async def admin() -> Studio:
    studio = await login(ADMIN_EMAIL, ADMIN_PASSWORD)
    try:
        yield studio
    finally:
        await studio.close()


@pytest.fixture
async def fresh_admin() -> Studio:
    """A real, throwaway sign-in for tests that revoke or inspect the session itself."""
    studio = await login(ADMIN_EMAIL, ADMIN_PASSWORD, fresh=True)
    try:
        yield studio
    finally:
        await studio.close()


@pytest.fixture
def direct_db():
    """An async-session factory for the few things the API cannot do.

    Deliberately a fresh engine per test: the app's global engine pools asyncpg
    connections bound to the loop that opened them, and pytest-asyncio runs every
    test on its own loop. `NullPool` never keeps one alive past the `with` block.
    """
    @contextlib.asynccontextmanager
    async def connect():
        engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            async with AsyncSession(engine) as session:
                try:
                    yield session
                    await session.commit()
                except Exception:
                    await session.rollback()
                    raise
        finally:
            await engine.dispose()

    return connect


@pytest.fixture
async def make_user(admin: Studio, direct_db):
    """Create throwaway accounts through the admin API (no public signup exists)."""
    created: list[Studio] = []

    async def _make(role: str = "user") -> Studio:
        # example.com is the one domain the email validator always accepts;
        # special-use TLDs such as .test are rejected by pydantic's EmailStr.
        email = f"t-{uuid.uuid4().hex[:10]}@example.com"
        password = uuid.uuid4().hex[:16]
        response = await admin.client.post(
            f"{BASE_URL}/api/admin/users",
            json={"email": email, "password": password, "role": role},
            headers=admin.headers(),
        )
        assert response.status_code == 201, response.text
        studio = await login(email, password)
        created.append(studio)
        return studio

    try:
        yield _make
    finally:
        # Release the sandboxes through the API before dropping the account: the Core
        # delete below removes the database rows by FK cascade, but nothing there tells
        # the Sandbox Manager, so every container the throwaway user had started would
        # keep holding one of the machine's global sandbox slots until its 24 h TTL.
        # That is how one run starves the next one of capacity.
        async def release(studio: Studio) -> None:
            listed = await studio.client.get(f"{BASE_URL}/api/sessions")
            if listed.status_code == 200:
                for item in listed.json().get("sessions", []):
                    await studio.delete_session(item["id"])

        for studio in created:
            try:
                await release(studio)
            except (RuntimeError, httpx.HTTPError, AssertionError):  # noqa: BLE001
                # Some tests sign their throwaway user out or close the client on
                # purpose. Sign in again just to hand the sandboxes back. A closed
                # httpx client raises the plain builtin RuntimeError — `httpx.RuntimeError`
                # does not exist, and naming it turns this handler into a teardown error
                # that hides the sandbox the run still owes the machine.
                try:
                    retry = await login(studio.email, studio.password, fresh=True)
                    try:
                        await release(retry)
                    finally:
                        await retry.close()
                except Exception:  # noqa: BLE001 - the TTL worker still collects it
                    pass
            await studio.close()
        # Throwaway accounts would otherwise pile up in the production database after
        # every run. A Core delete, not an ORM instance delete: the ORM only sees the
        # relationship and tries to null out owner_id, while the database FK already
        # cascades to sessions, messages and tool runs.
        from app.models import User

        async with direct_db() as db:
            await db.execute(delete(User).where(User.id.in_([s.id for s in created])))


@pytest.fixture
async def sandbox_manager() -> SandboxClient:
    """One client per test: pytest-asyncio gives every test its own event loop."""
    async with httpx.AsyncClient(timeout=300) as client:
        yield SandboxClient(settings.sandbox_manager_url, settings.sandbox_manager_token, client)


@pytest.fixture(scope="session")
def workspaces_root() -> Path:
    return Path(os.environ.get("WORKSPACES_ROOT", "/var/lib/agentstudio/workspaces"))


@pytest.fixture
async def runtime(sandbox_manager: SandboxClient):
    """Throwaway sandboxes created straight on the manager, bypassing the policy layer.

    Deliberate: these tests ask whether the OS/runtime containment still holds when
    the application-side checks are skipped entirely.
    """
    created: list[str] = []
    uid = {"next": 25_000}

    async def _new(**overrides: Any) -> str:
        session_id = rand_session_id()
        limits = {"memory_mb": 1024, "cpu": 0.5, "pids": 64, "workspace_mb": 128}
        limits.update(overrides)
        uid["next"] += 1
        await sandbox_manager.ensure(session_id, uid["next"], limits)
        created.append(session_id)
        return session_id

    yield _new
    for session_id in created:
        try:
            await sandbox_manager.destroy(session_id)
        except SandboxError:
            pass


def rand_session_id() -> str:
    return uuid.uuid4().hex


def meta_of(root: Path, session_id: str) -> dict[str, Any]:
    """The manager's own record of a sandbox, read from the host workspace root."""
    return json.loads((root / f"{session_id}.meta.json").read_text())


def workspace_exists(root: Path, session_id: str) -> bool:
    return (root / session_id).exists()


def wait_for(predicate, timeout: float = 60.0, interval: float = 1.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False
