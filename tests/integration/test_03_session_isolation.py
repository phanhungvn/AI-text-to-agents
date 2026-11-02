"""Mandatory test 3 — isolation between two sessions belonging to the same user."""
from __future__ import annotations

import pytest

from helpers import BASE_URL, call_tool, meta_of, workspace_exists

from app.sandbox.client import SandboxError


def _field(stdout: str, key: str) -> str:
    for token in stdout.split():
        if token.startswith(f"{key}="):
            return token.split("=", 1)[1]
    return ""


@pytest.mark.asyncio
async def test_two_sessions_get_different_uid_and_container(runtime, sandbox_manager,
                                                           workspaces_root):
    first = await runtime()
    second = await runtime()
    assert meta_of(workspaces_root, first)["uid"] != meta_of(workspaces_root, second)["uid"]
    assert workspace_exists(workspaces_root, first) and workspace_exists(workspaces_root, second)

    a = await sandbox_manager.stats(first)
    b = await sandbox_manager.stats(second)
    assert a["state"] == b["state"] == "running", (a, b)
    assert a["sandbox_id"] == first and b["sandbox_id"] == second

    health = await sandbox_manager.health()
    assert health["runtime"] == "runsc" and health["runtime_available"], health


@pytest.mark.asyncio
async def test_files_of_one_session_are_invisible_in_the_other(runtime, sandbox_manager):
    first = await runtime()
    second = await runtime()
    await call_tool(sandbox_manager, first, "write_file",
                    {"path": "outputs/bi-mat.md", "content": "chỉ của phiên A"})

    listing = await call_tool(sandbox_manager, second, "list_files", {"path": "outputs"})
    assert listing["ok"], listing
    assert all(item["path"] != "outputs/bi-mat.md" for item in listing["data"]["entries"])

    with pytest.raises(SandboxError):
        await sandbox_manager.read(second, "outputs/bi-mat.md")

    # Reaching for the neighbour's host workspace directory also fails.
    probe = await call_tool(sandbox_manager, second, "run_python", {
        "code": "import os\n"
                f"print('seen=%s' % os.path.exists('/var/lib/agentstudio/workspaces/{first}'))\n"
    })
    assert "seen=False" in probe["stdout"], probe["stdout"]


@pytest.mark.asyncio
async def test_sandbox_runs_unprivileged_as_its_own_uid(runtime, sandbox_manager,
                                                        workspaces_root):
    session_id = await runtime()
    out = await call_tool(sandbox_manager, session_id, "run_python", {
        "code": "import os\nprint('uid=%d gid=%d root=%s' % "
                "(os.getuid(), os.getgid(), os.getuid() == 0))\n"
    })
    stdout = out["stdout"]
    assert "root=False" in stdout, stdout
    assert int(_field(stdout, "uid")) == meta_of(workspaces_root, session_id)["uid"]


@pytest.mark.asyncio
async def test_host_processes_are_not_visible(runtime, sandbox_manager):
    session_id = await runtime()
    listing = await call_tool(sandbox_manager, session_id, "run_python", {
        "code": "import os\n"
                "names = []\n"
                "for entry in os.listdir('/proc'):\n"
                "    if not entry.isdigit():\n"
                "        continue\n"
                "    try:\n"
                "        names.append(open('/proc/%s/comm' % entry).read().strip())\n"
                "    except OSError:\n"
                "        pass\n"
                "print('count=%d %s' % (len(names), ' '.join(names)))\n"
    })
    stdout = listing["stdout"]
    assert listing["ok"], listing
    # A fresh sandbox runs the CLI and its interpreter, not the whole host.
    assert int(_field(stdout, "count")) <= 10, stdout
    for hidden in ("dockerd", "uvicorn", "sshd", "runsc", "postgres"):
        assert hidden not in stdout, f"tiến trình host rò vào sandbox: {hidden}"


@pytest.mark.asyncio
async def test_api_sessions_do_not_share_workspace_state(admin):
    """Two sessions created through the public API never expose each other's files."""
    first = await admin.create_session("phiên 1")
    second = await admin.create_session("phiên 2")
    try:
        await admin.upload(first["id"], "a.txt", b"only in one")
        files_a = await admin.client.get(f"{BASE_URL}/api/sessions/{first['id']}/files",
                                        headers=admin.headers())
        files_b = await admin.client.get(f"{BASE_URL}/api/sessions/{second['id']}/files",
                                        headers=admin.headers())
        listed_a = [f["rel_path"] for f in files_a.json()["files"] if f["type"] == "file"]
        listed_b = [f["rel_path"] for f in files_b.json()["files"] if f["type"] == "file"]
        assert listed_a == ["inputs/a.txt"], listed_a
        assert listed_b == [], listed_b
    finally:
        for session in (first, second):
            await admin.delete_session(session["id"])
