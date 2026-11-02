"""Mandatory test 6 — resource exhaustion: infinite loop, memory hog, fork bomb,
output flood and the global sandbox cap.
"""
from __future__ import annotations

import asyncio

import pytest

from helpers import call_tool, code_probe

from app.sandbox.client import SandboxError


@pytest.mark.asyncio
async def test_infinite_loop_is_stopped(runtime, sandbox_manager):
    session_id = await runtime()
    result = await call_tool(sandbox_manager, session_id, "run_python", code_probe(
        "i = 0\nwhile True:\n    i += 1\n"
    ) | {"timeout_s": 8}, timeout_s=40)
    assert result["_timed_out"] or result["timed_out"], result
    assert result["ok"] is False, result
    # The sandbox survives and still serves the next call.
    follow_up = await call_tool(sandbox_manager, session_id, "run_python",
                                 code_probe("print('alive=1')\n"))
    assert "alive=1" in follow_up["stdout"], follow_up


@pytest.mark.asyncio
async def test_memory_hog_is_contained(runtime, sandbox_manager):
    """The floor is the manager's: a program is capped at 80% of the sandbox memory."""
    session_id = await runtime(memory_mb=1024)
    result = await call_tool(sandbox_manager, session_id, "run_python", code_probe(
        "chunks = []\n"
        "while True:\n"
        "    chunks.append(bytearray(32 * 1024 * 1024))\n"
    ), timeout_s=90)
    assert result["ok"] is False, result
    assert "MemoryError" in result["stderr"] or result["_exit_code"] != 0, result

    follow_up = await call_tool(sandbox_manager, session_id, "run_python",
                                 code_probe("print('mem_alive=1')\n"))
    assert "mem_alive=1" in follow_up["stdout"], follow_up


@pytest.mark.asyncio
async def test_fork_bomb_is_limited(runtime, sandbox_manager):
    session_id = await runtime(pids=32)
    result = await call_tool(sandbox_manager, session_id, "run_python", code_probe(
        "import os, time\n"
        "made = 0\n"
        "for _ in range(2000):\n"
        "    try:\n"
        "        pid = os.fork()\n"
        "    except OSError:\n"
        "        break\n"
        "    if pid == 0:\n"
        "        time.sleep(2)\n"
        "        os._exit(0)\n"
        "    made += 1\n"
        "print('forked=%d' % made)\n"
    ), timeout_s=90)
    stdout = result.get("stdout", "")
    assert "forked=2000" not in stdout, result
    # Whether or not the script survived, the sandbox is still reachable afterwards.
    stats = await sandbox_manager.stats(session_id)
    assert stats["state"] in ("running", "stopped"), stats


@pytest.mark.asyncio
async def test_output_flood_is_bounded(runtime, sandbox_manager):
    session_id = await runtime()
    result = await call_tool(sandbox_manager, session_id, "run_python", code_probe(
        "for i in range(30000):\n"
        "    print('x' * 200)\n"
    ), timeout_s=90)
    assert len(result["stdout"]) <= 20_000 + 2_000, len(result["stdout"])
    assert result["ok"], result


@pytest.mark.asyncio
async def test_command_timeout_cannot_be_extended_by_the_model(runtime, sandbox_manager):
    """A caller asking for 10 000 seconds still gets the runtime ceiling."""
    session_id = await runtime()
    result = await call_tool(sandbox_manager, session_id, "run_python", {
        "code": "import time\nwhile True:\n    time.sleep(1)\n", "timeout_s": 10_000,
    }, timeout_s=70)
    assert result["timed_out"] or not result["ok"], result
    assert result["data"]["duration_ms"] < 320_000, result["data"]["duration_ms"]


@pytest.mark.asyncio
async def test_global_sandbox_cap_rejects_new_sandboxes(sandbox_manager):
    """Backpressure: when the machine is full the manager says no instead of swapping."""
    health = await sandbox_manager.health()
    cap = int(health["cap"])
    created = []
    try:
        for index in range(cap + 1):
            session_id = _sid()
            try:
                await sandbox_manager.ensure(session_id, 30_000 + index, {
                    "memory_mb": 128, "cpu": 0.1, "pids": 16, "workspace_mb": 32})
                created.append(session_id)
            except SandboxError as exc:
                assert exc.code == "capacity_full", (exc.code, exc)
                assert exc.status == 503, exc.status
                return
        pytest.fail(f"Manager không từ chối dù đã vượt cap={cap}")
    finally:
        await asyncio.gather(*(sandbox_manager.destroy(sid) for sid in created),
                             return_exceptions=True)


def _sid() -> str:
    import uuid
    return uuid.uuid4().hex
