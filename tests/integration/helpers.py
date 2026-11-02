"""Helpers shared by the integration suite.

Two ways to drive the sandbox are used on purpose:
  * ``call_tool`` talks to the Sandbox Manager directly, so a runtime-level test
    still passes when the application/policy layer is bypassed.
  * ``agent_turn`` goes through the chat SSE endpoint, which is the only path a
    real user (or a prompt injection) has.
"""
from __future__ import annotations

import json
import os
import uuid
from typing import Any

import pytest

from app.sandbox.client import ExecResult, SandboxClient

BASE_URL = os.environ.get("TEST_BASE_URL", "http://backend:8000")
CLI_ARGV = ["/usr/local/bin/python3", "/opt/agenttools/cli.py"]

# Spelled out literally on purpose: the contract demands this exact wording, so a
# test must fail if the application ever changes it.
EXPIRED_MESSAGE = ("Phiên làm việc đã kết thúc sau 24 giờ. "
                   "Môi trường tạm thời và các file của phiên đã được xóa.")


def make_dsn(url: str) -> str:
    """The app uses the SQLAlchemy async driver scheme; asyncpg wants the plain one."""
    return url.replace("postgresql+asyncpg://", "postgresql://")


async def require_ai(studio) -> None:
    """Agent-level tests are meaningless without a configured AI provider."""
    health = await studio.client.get(f"{BASE_URL}/api/health")
    if not health.json().get("ai_configured"):
        pytest.skip("AI API chưa được cấu hình — bỏ qua kiểm thử end-to-end")


async def call_tool(manager: SandboxClient, session_id: str, tool: str,
                    arguments: dict[str, Any], *, timeout_s: int = 90) -> dict[str, Any]:
    result = await manager.exec_tool(session_id, CLI_ARGV + [tool, "-"], timeout_s,
                                     stdin=json.dumps(arguments).encode())
    return tool_output(result)


def tool_output(result: ExecResult) -> dict[str, Any]:
    """The CLI prints exactly one JSON object; anything else is a runtime failure."""
    stripped = result.stdout.strip()
    if not stripped.startswith("{"):
        raise AssertionError(
            f"CLI không trả JSON (exit={result.exit_code}, timed_out={result.timed_out}).\n"
            f"stdout={result.stdout[:2000]!r}\nstderr={result.stderr[:2000]!r}"
        )
    payload = json.loads(stripped)
    payload["_exit_code"] = result.exit_code
    payload["_timed_out"] = result.timed_out
    return payload


def code_probe(body: str) -> dict[str, Any]:
    """Inline Python snippet; the caller asserts on the printed markers."""
    return {"code": body, "timeout_s": 60}


def manager_base() -> str:
    return os.environ.get("SANDBOX_MANAGER_URL", "http://sandbox-manager:9000").rstrip("/")


def unique_path(prefix: str, ext: str) -> str:
    return f"outputs/{prefix}_{uuid.uuid4().hex[:8]}{ext}"


def meta_of(root, session_id: str) -> dict[str, Any]:
    """The manager's own record of a sandbox, read from the host workspace root."""
    return json.loads((root / f"{session_id}.meta.json").read_text())


def workspace_exists(root, session_id: str) -> bool:
    """True while any host-side trace of the session is left on disk.

    The manager keeps its `<id>.meta.json` beside the tree, not inside it, so a
    teardown that only removed the directory used to leave the record behind.
    """
    return ((root / session_id).exists()
            or (root / f"{session_id}.meta.json").exists())


def contains_vietnamese(text: str) -> bool:
    markers = ("ồ", "ế", "uyện", "Tiếng", "người")
    return any(marker in text for marker in markers)
