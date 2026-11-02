"""Sandbox Manager — the only service that may talk to the container runtime.

It is trusted, loopback/internal-network only, token authenticated, and it is
the sole creator of sandbox containers. The chat agent, the backend API and the
browser can never reach the Docker socket: they can only ask this service for a
sandbox bound to a session id they already own (ownership is checked by the
backend before it calls here).
"""
from __future__ import annotations

import asyncio
import base64
import hmac
import logging
import json
import os
import re
import shutil
import socket
import stat
import threading
import time
from pathlib import Path
from typing import Any

import docker
from docker.errors import APIError, NotFound
from docker.types import Mount, Ulimit
from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.responses import JSONResponse

RUNTIME = os.environ.get("SANDBOX_RUNTIME", "runsc")
IMAGE = os.environ.get("SANDBOX_IMAGE", "agentstudio-sandbox:latest")
WORKSPACES = Path(os.environ.get("WORKSPACES_ROOT", "/var/lib/agentstudio/workspaces"))
TOKEN = os.environ.get("SANDBOX_MANAGER_TOKEN", "")
GLOBAL_CAP = int(os.environ.get("GLOBAL_SANDBOX_CAP", "4"))
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", str(25 * 1024 * 1024)))
MAX_STDIN_BYTES = 2 * 1024 * 1024
LABEL = "agentstudio.sandbox"

SESSION_RE = re.compile(r"^[0-9a-f]{32}$")
SUBDIRS = ("inputs", "outputs", "temp", "scripts", "logs")
SEGMENT_RE = re.compile(r"^[^/\x00-\x1f<>:\"|?*\\]{1,160}$")

# Even a compromised backend must not be able to ask the manager to run arbitrary
# binaries inside a sandbox: the sandbox CLI is the only entry point, named by exact
# argv prefix. The image's own interpreter is required; Debian's /usr/bin/python3 has
# none of the document libraries the CLI imports.
ALLOWED_ARGV = ["/usr/local/bin/python3", "/opt/agenttools/cli.py"]

log = logging.getLogger("agentstudio.sandbox-manager")

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
client = docker.from_env(timeout=60)


class Failure(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "sandbox_error") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


@app.exception_handler(Failure)
async def _failure_handler(_: Request, exc: Failure) -> JSONResponse:
    return JSONResponse({"error": {"code": exc.code, "message": exc.message}}, status_code=exc.status)


@app.exception_handler(Exception)
async def _unexpected_handler(request: Request, exc: Exception) -> JSONResponse:
    """A stable error body for the backend to log; the traceback stays in this service."""
    log.exception("Sandbox Manager gặp lỗi bất thường: %s %s — %s",
                  request.method, request.url.path, type(exc).__name__)
    return JSONResponse({"error": {"code": "runtime_error",
                                   "message": f"Lỗi Sandbox Manager: {type(exc).__name__}"}},
                        status_code=500)


def require_token(authorization: str = Header(default="")) -> None:
    if not TOKEN:
        raise Failure("Sandbox Manager chưa được cấu hình token.", 500, "misconfigured")
    provided = authorization.removeprefix("Bearer ").strip()
    if not hmac.compare_digest(provided, TOKEN):
        raise Failure("Không được phép.", 401, "unauthorized")


def check_session(session_id: str) -> str:
    if not SESSION_RE.match(session_id):
        raise Failure("Session id không hợp lệ.", 400, "bad_session")
    return session_id


def resolve_rel(raw: str) -> str:
    """Same path algebra as the backend, re-checked here (defence in depth)."""
    candidate = (raw or "").strip().replace("\\", "/")
    if not candidate or len(candidate) > 512:
        raise Failure("Đường dẫn không hợp lệ.", 400, "bad_path")
    parts: list[str] = []
    for segment in candidate.split("/"):
        if segment in ("", "."):
            continue
        if segment == "..":
            raise Failure("Không cho phép traversal.", 400, "bad_path")
        if not SEGMENT_RE.match(segment):
            raise Failure("Tên file không hợp lệ.", 400, "bad_path")
        parts.append(segment)
    if not parts or parts[0] not in SUBDIRS:
        raise Failure("Đường dẫn phải nằm trong workspace.", 400, "bad_path")
    return "/".join(parts)


def workspace_dir(session_id: str) -> Path:
    root = WORKSPACES.resolve()
    target = (root / session_id)
    resolved = target.resolve()
    if not str(resolved).startswith(str(root) + os.sep):
        raise Failure("Đường dẫn workspace ngoài phạm vi.", 400, "bad_path")
    return target


def meta_path(session_id: str) -> Path:
    return WORKSPACES / f"{session_id}.meta.json"


def read_meta(session_id: str) -> dict[str, Any]:
    path = meta_path(session_id)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def write_meta(session_id: str, meta: dict[str, Any]) -> None:
    WORKSPACES.mkdir(parents=True, exist_ok=True)
    meta_path(session_id).write_text(json.dumps(meta, sort_keys=True))
    os.chmod(meta_path(session_id), 0o600)


def mark_used(session_id: str) -> None:
    """Stamp the sandbox's record so the orphan sweep can tell it is still working."""
    path = meta_path(session_id)
    if path.exists():
        os.utime(path, None)


def idle_seconds(session_id: str) -> float:
    """Seconds since this sandbox last ran a command (or was created)."""
    path = meta_path(session_id)
    if path.exists():
        return max(0.0, time.time() - path.stat().st_mtime)
    workspace = WORKSPACES / session_id
    if workspace.exists():
        return max(0.0, time.time() - workspace.stat().st_mtime)
    return 0.0


def host_path_inside(session_dir: Path, rel: str) -> Path:
    target = (session_dir / rel).resolve()
    root = session_dir.resolve()
    if root != target and root not in target.parents:
        raise Failure("Đường dẫn vượt ra ngoài workspace.", 400, "bad_path")
    return target


def dir_bytes(path: Path) -> int:
    total = 0
    for base, dirs, files in os.walk(path, followlinks=False):
        for name in dirs:
            try:
                st = os.lstat(os.path.join(base, name))
                total += st.st_blocks * 512
            except OSError:
                pass
        for name in files:
            try:
                st = os.lstat(os.path.join(base, name))
                total += st.st_blocks * 512
            except OSError:
                pass
    return total


def sandbox_container(session_id: str):
    try:
        return client.containers.get(f"asb-{session_id}")
    except NotFound:
        return None
    except APIError as exc:
        raise Failure(f"Lỗi runtime: {exc.explanation}", 500, "runtime_error") from exc


def running_sandboxes() -> list[Any]:
    try:
        return client.containers.list(all=True, filters={"label": f"{LABEL}=1"})
    except APIError as exc:
        raise Failure(f"Lỗi runtime: {exc.explanation}", 500, "runtime_error") from exc


def prepare_workspace(session_dir: Path, uid: int) -> None:
    """Create the session tree owned outright by the session's private uid.

    Each session gets 0700 directories belonging to its own uid, so a process that
    somehow reached the host filesystem could still not read a sibling session. This
    service holds CAP_CHOWN, CAP_DAC_OVERRIDE and CAP_FOWNER to set and later erase
    that tree; nothing else on the host is reachable from it.
    """
    session_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(session_dir, 0o700)
    os.chown(session_dir, uid, uid)
    for sub in SUBDIRS:
        path = session_dir / sub
        path.mkdir(exist_ok=True, mode=0o700)
        os.chmod(path, 0o700)
        os.chown(path, uid, uid)
    for base, dirs, files in os.walk(session_dir):
        for name in dirs + files:
            target = Path(base) / name
            try:
                os.chown(target, uid, uid, follow_symlinks=False)
            except OSError:
                pass


def create_sandbox(session_id: str, uid: int, memory_mb: int, cpu: float,
                   pids: int, workspace_mb: int) -> dict[str, Any]:
    existing = sandbox_container(session_id)
    if existing is not None:
        if existing.status != "running":
            try:
                existing.start()
            except APIError as exc:
                raise Failure(f"Không khởi động được sandbox: {exc.explanation}", 500, "runtime_error")
        return {"sandbox_id": session_id, "state": "running", "reused": True}

    # Backpressure counts everything not yet exited: a container created a moment ago can
    # still report "created" when the next request arrives, and that window would let a
    # burst exceed the cap.
    occupying = [c for c in running_sandboxes() if c.status != "exited"]
    if len(occupying) >= GLOBAL_CAP:
        raise Failure(
            "Máy chủ hết suất sandbox, vui lòng thử lại sau.", 503, "capacity_full"
        )

    session_dir = workspace_dir(session_id)
    prepare_workspace(session_dir, uid)
    # runsc needs room for its own gofer/sentry processes: below this the sandbox
    # fails to start with "cannot read client sync file". The CLI caps each program at
    # 80% of this with RLIMIT_AS, and numpy/matplotlib alone reserve close to 600 MB,
    # so a smaller sandbox could not hold the floor that document tools need.
    # 1 GB is also what gVisor itself wants: at 768 MB the sentry runs out of its own
    # memcg under load and the sandbox is OOM-killed mid-command.
    limits_mb = max(int(memory_mb), 1024)
    # gVisor implements each guest task as a host thread, so the pids cgroup is shared
    # with the runtime's own threads. Doubling it keeps a guest process limit that is
    # exactly what the session asked for: without the headroom the cgroup rejects a fork
    # inside the sentry and the whole sandbox exits instead of the program getting EAGAIN.
    pids_cap = max(int(pids), 16)
    write_meta(session_id, {"uid": uid, "memory_mb": limits_mb, "cpu": float(cpu),
                            "pids": pids_cap, "workspace_mb": int(workspace_mb)})

    labels = {LABEL: "1", "agentstudio.session": session_id, "agentstudio.uid": str(uid)}
    try:
        client.containers.run(
            image=IMAGE,
            command=["/bin/sleep", "infinity"],
            name=f"asb-{session_id}",
            detach=True,
            runtime=RUNTIME,
            user=f"{uid}:{uid}",
            read_only=True,
            network_mode="none",
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            tmpfs={"/tmp": "rw,nosuid,nodev,size=128m"},
            mounts=[Mount(type="bind", source=str(session_dir), target="/workspace", read_only=False)],
            mem_limit=f"{limits_mb}m",
            memswap_limit=f"{limits_mb}m",
            mem_swappiness=0,
            nano_cpus=max(int(float(cpu) * 1_000_000_000), 100_000_000),
            pids_limit=max(pids_cap * 4, 128),
            shm_size=64 * 1024 * 1024,
            ulimits=[
                Ulimit(name="nproc", soft=pids_cap * 2, hard=pids_cap * 2),
                Ulimit(name="nofile", soft=512, hard=1024),
                Ulimit(name="fsize", soft=workspace_mb * 1024 * 1024, hard=workspace_mb * 1024 * 1024),
                Ulimit(name="core", soft=0, hard=0),
            ],
            environment={
                "HOME": "/tmp",
                "TMPDIR": "/tmp",
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "LANG": "C.UTF-8",
                "LC_ALL": "C.UTF-8",
                "PYTHONDONTWRITEBYTECODE": "1",
                "WORKSPACE_QUOTA_MB": str(workspace_mb),
                # The sandbox CLI reads these to bound each user program with prlimit,
                # so a runaway process fails inside itself instead of taking the
                # sandbox down through the cgroup OOM killer.
                "SANDBOX_MEMORY_MB": str(limits_mb),
                "SANDBOX_PIDS": str(pids_cap),
            },
            labels=labels,
            # tini as PID 1: without a reaper, the zombies a fork bomb leaves behind keep
            # occupying the session's process quota and the next program cannot start any
            # thread at all.
            init=True,
            privileged=False,
            publish_all_ports=False,
            auto_remove=False,
            oom_kill_disable=False,
        )
    except APIError as exc:
        raise Failure(f"Không tạo được sandbox: {exc.explanation}", 500, "runtime_error") from exc
    return {"sandbox_id": session_id, "state": "running", "reused": False}


@app.get("/v1/health", dependencies=[Depends(require_token)])
async def health() -> dict[str, Any]:
    info = client.info()
    return {
        "status": "ok",
        "runtime": RUNTIME,
        "runtime_available": RUNTIME in (info.get("Runtimes") or {}),
        "image": IMAGE,
        "running": len([c for c in running_sandboxes() if c.status == "running"]),
        "cap": GLOBAL_CAP,
    }


@app.get("/v1/capacity", dependencies=[Depends(require_token)])
async def capacity() -> dict[str, Any]:
    statvfs = os.statvfs(WORKSPACES)
    with open("/proc/meminfo") as handle:
        mem = {line.split(":")[0]: int(line.split()[1]) for line in handle if ":" in line}
    with open("/proc/loadavg") as handle:
        load1 = float(handle.read().split()[0])
    free_gb = round(statvfs.f_bavail * statvfs.f_frsize / 1024**3, 2)
    total_gb = round(statvfs.f_blocks * statvfs.f_frsize / 1024**3, 2)
    containers = running_sandboxes()
    return {
        "running": len([c for c in containers if c.status == "running"]),
        "total": len(containers),
        "cap": GLOBAL_CAP,
        "cpu_count": os.cpu_count() or 0,
        "load_1m": load1,
        "cpu_pct": round(100 * load1 / max(1, os.cpu_count() or 1), 1),
        "mem_total_mb": mem.get("MemTotal", 0) // 1024,
        "mem_available_mb": mem.get("MemAvailable", 0) // 1024,
        "disk_free_gb": free_gb,
        "disk_total_gb": total_gb,
        "disk_used_gb": round(total_gb - free_gb, 2),
    }


@app.post("/v1/sessions/{session_id}", dependencies=[Depends(require_token)])
async def ensure(session_id: str, body: dict[str, Any]) -> dict[str, Any]:
    check_session(session_id)
    uid = int(body.get("uid") or 0)
    if uid < 10_000 or uid > 60_000:
        raise Failure("uid ngoài phạm vi cho phép.", 400, "bad_uid")
    return await asyncio.to_thread(
        create_sandbox,
        session_id,
        uid,
        int(body.get("memory_mb", 1024)),
        float(body.get("cpu", 1.0)),
        int(body.get("pids", 64)),
        int(body.get("workspace_mb", 512)),
    )


@app.get("/v1/sessions/{session_id}", dependencies=[Depends(require_token)])
async def status(session_id: str) -> dict[str, Any]:
    check_session(session_id)
    container = sandbox_container(session_id)
    session_dir = workspace_dir(session_id)
    used = dir_bytes(session_dir) if session_dir.exists() else 0
    if container is None:
        return {"state": "none", "sandbox_id": None, "disk_kb": used // 1024}

    stats: dict[str, float] = {}
    if container.status == "running":
        try:
            raw = await asyncio.to_thread(lambda: container.stats(stream=False))
            mem = raw.get("memory_stats") or {}
            cpu_delta = (raw.get("cpu_stats", {}).get("cpu_usage", {}).get("total_usage", 0)
                         - raw.get("precpu_stats", {}).get("cpu_usage", {}).get("total_usage", 0))
            system_delta = (raw.get("cpu_stats", {}).get("system_cpu_usage", 0)
                            - raw.get("precpu_stats", {}).get("system_cpu_usage", 0))
            stats = {
                "mem_mb": round((mem.get("usage", 0) or 0) / 1024 / 1024, 1),
                "mem_limit_mb": round((mem.get("limit", 0) or 0) / 1024 / 1024, 1),
                "cpu_pct": round((cpu_delta / system_delta) * 100, 1) if system_delta else 0.0,
            }
        except Exception:
            stats = {"mem_mb": 0.0, "mem_limit_mb": 0.0, "cpu_pct": 0.0}
    return {
        "state": "running" if container.status == "running" else "stopped",
        "sandbox_id": session_id,
        "disk_kb": used // 1024,
        "stats": stats,
        "created": container.attrs.get("Created"),
    }


@app.post("/v1/sessions/{session_id}/exec", dependencies=[Depends(require_token)])
async def exec_in_sandbox(session_id: str, body: dict[str, Any]) -> dict[str, Any]:
    check_session(session_id)
    argv = body.get("argv")
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        raise Failure("argv phải là mảng chuỗi.", 400, "bad_argv")
    if len(argv) > 64 or any(len(a) > 8_000 for a in argv):
        raise Failure("argv vượt quá giới hạn.", 400, "bad_argv")
    timeout_s = min(max(int(body.get("timeout_s", 60)), 1), 300)
    try:
        stdin = base64.b64decode(body.get("stdin_b64") or b"", validate=True)
    except ValueError:
        raise Failure("stdin không hợp lệ.", 400, "bad_stdin")
    if len(stdin) > MAX_STDIN_BYTES:
        raise Failure("Payload vượt quá giới hạn.", 413, "too_large")

    container = sandbox_container(session_id)
    if container is None:
        raise Failure("Chưa có sandbox cho phiên này.", 409, "no_sandbox")
    if container.status != "running":
        try:
            await asyncio.to_thread(container.start)
        except APIError as exc:
            raise Failure(f"Không khởi động được sandbox: {exc.explanation}", 500, "runtime_error")

    if argv[:2] != ALLOWED_ARGV:
        raise Failure("Câu lệnh không nằm trong danh sách được phép.", 403, "argv_denied")
    # Stamp the record first: a long command must not be mistaken for an orphan and
    # deleted while it is still producing output.
    mark_used(session_id)
    wrapped = ["/usr/bin/timeout", "-k", "5", str(timeout_s)] + argv
    started = time.monotonic()
    uid = int(container.labels.get("agentstudio.uid", "0") or 0)

    def run() -> tuple[int, bytes, bytes]:
        api = client.api
        exec_id = api.exec_create(
            container.id, cmd=wrapped, stdin=bool(stdin), stdout=True, stderr=True,
            workdir="/workspace", user=f"{uid}:{uid}" if uid else None,
            environment={"HOME": "/tmp", "TMPDIR": "/tmp", "LANG": "C.UTF-8",
                         "LC_ALL": "C.UTF-8", "PATH": "/usr/local/bin:/usr/bin:/bin",
                         # Lets the CLI finish its own report before this exec is killed,
                         # so a timed-out run still returns partial output instead of nothing.
                         "EXEC_TIMEOUT_S": str(timeout_s)},
        )["Id"]
        sock = api.exec_start(exec_id, tty=False, socket=True, demux=True)
        raw = getattr(sock, "_sock", sock)
        output: list[tuple[bytes, bytes]] = []
        writer = None
        if stdin:
            writer = threading.Thread(target=_write_stdin, args=(raw, stdin), daemon=True)
            writer.start()
        try:
            for out, err in _read_stream(raw):
                output.append((out, err))
        finally:
            if writer is not None:
                writer.join(timeout=10)
            try:
                raw.close()
            except Exception:
                pass
        inspect = api.exec_inspect(exec_id)
        return (int(inspect.get("ExitCode", -1)),
                b"".join(o for o, _ in output), b"".join(e for _, e in output))

    try:
        exit_code, stdout, stderr = await asyncio.wait_for(
            asyncio.to_thread(run), timeout=timeout_s + 20
        )
        timed_out = exit_code == 124
    except asyncio.TimeoutError:
        await _hard_restart(session_id)
        return {
            "exit_code": 124, "stdout_b64": "", "stderr_b64": base64.b64encode(
                b"timeout: lenh bi dung").decode(), "timed_out": True,
            "truncated": False, "duration_ms": int((time.monotonic() - started) * 1000),
        }
    except APIError as exc:
        raise Failure(f"Lỗi thực thi: {exc.explanation}", 500, "runtime_error") from exc

    limit = 200_000
    truncated = len(stdout) > limit or len(stderr) > limit
    return {
        "exit_code": exit_code,
        "stdout_b64": base64.b64encode(stdout[:limit]).decode(),
        "stderr_b64": base64.b64encode(stderr[:limit]).decode(),
        "timed_out": timed_out,
        "truncated": truncated,
        "duration_ms": int((time.monotonic() - started) * 1000),
    }


def _write_stdin(sock: Any, payload: bytes) -> None:
    """Push the call payload into the container, then half-close so stdin sees EOF."""
    try:
        sock.sendall(payload)
        sock.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def _read_stream(stream) -> Any:
    """Yield (stdout_chunk, stderr_chunk) from a demultiplexed exec socket."""
    from docker.utils.socket import STDERR, STDOUT, frames_iter

    for stream_key, chunk in frames_iter(stream, tty=False):
        if not chunk:
            continue
        if stream_key == STDERR:
            yield b"", chunk
        elif stream_key == STDOUT:
            yield chunk, b""


async def _hard_restart(session_id: str) -> None:
    """Kill every process in a sandbox by recreating its container."""
    container = sandbox_container(session_id)
    if container is None:
        return
    meta = read_meta(session_id)
    uid = int(meta.get("uid") or container.labels.get("agentstudio.uid", "0") or 0)

    def _do() -> None:
        try:
            container.remove(force=True)
        except APIError:
            pass
        session_dir = workspace_dir(session_id)
        if session_dir.exists():
            prepare_workspace(session_dir, uid or 10_000)
        create_sandbox(session_id, uid or 10_000, int(meta.get("memory_mb", 1024)),
                       float(meta.get("cpu", 1.0)), int(meta.get("pids", 64)),
                       int(meta.get("workspace_mb", 512)))

    await asyncio.to_thread(_do)


@app.post("/v1/sessions/{session_id}/cancel", dependencies=[Depends(require_token)])
async def cancel(session_id: str) -> dict[str, Any]:
    check_session(session_id)
    await _hard_restart(session_id)
    return {"ok": True, "state": "running"}


@app.post("/v1/sessions/{session_id}/stop", dependencies=[Depends(require_token)])
async def stop(session_id: str) -> dict[str, Any]:
    check_session(session_id)
    container = sandbox_container(session_id)
    if container is None:
        return {"ok": True, "state": "none"}
    await asyncio.to_thread(lambda: container.stop(timeout=2))
    return {"ok": True, "state": "stopped"}


@app.delete("/v1/sessions/{session_id}", dependencies=[Depends(require_token)])
async def destroy(session_id: str) -> dict[str, Any]:
    check_session(session_id)
    freed = 0
    session_dir = workspace_dir(session_id)
    if session_dir.exists():
        freed = dir_bytes(session_dir)

    def _do() -> None:
        container = sandbox_container(session_id)
        if container is not None:
            try:
                container.remove(force=True, v=True)
            except APIError:
                pass
        if session_dir.exists():
            _rmtree_writable(session_dir)
        # The manager's own record lives beside the tree, not inside it, so removing the
        # tree never reaches it. Without this every session that ever ran leaves a
        # .meta.json on the host indefinitely — the one trace the 24 h destruction
        # promise has to cover, since it holds the session's uid and last-used stamp.
        meta = meta_path(session_id)
        if meta.exists():
            meta.unlink()

    await asyncio.to_thread(_do)
    return {"ok": True, "state": "destroyed", "bytes_freed": freed}


def _rmtree_writable(path: Path) -> None:
    for base, dirs, files in os.walk(path):
        for name in dirs + files:
            try:
                os.chmod(Path(base) / name, stat.S_IWUSR)
            except OSError:
                pass
    shutil.rmtree(path, ignore_errors=True)


@app.post("/v1/sessions/{session_id}/files/write", dependencies=[Depends(require_token)])
async def write_file(session_id: str, path: str, request: Request) -> dict[str, Any]:
    check_session(session_id)
    rel = resolve_rel(path)
    body = await request.body()
    if len(body) > MAX_UPLOAD_BYTES:
        raise Failure("File vượt quá giới hạn upload.", 413, "too_large")
    session_dir = workspace_dir(session_id)
    if not session_dir.exists():
        raise Failure("Chưa có workspace cho phiên này.", 409, "no_sandbox")
    quota_mb = int(os.environ.get("WORKSPACE_QUOTA_MB", "512"))
    if dir_bytes(session_dir) + len(body) > quota_mb * 1024 * 1024:
        raise Failure("Không gian lưu trữ của phiên đã đầy.", 507, "workspace_full")
    target = host_path_inside(session_dir, rel)
    if target.is_symlink():
        raise Failure("Không cho phép symlink.", 400, "bad_path")
    target.parent.mkdir(parents=True, exist_ok=True)
    uid = int(_session_uid(session_id))
    with open(target, "wb") as handle:
        handle.write(body)
    os.chown(target, uid, uid)
    os.chmod(target, 0o600)
    return {"ok": True, "rel_path": rel, "size": len(body)}


@app.get("/v1/sessions/{session_id}/files/read", dependencies=[Depends(require_token)])
async def read_file(session_id: str, path: str) -> Response:
    check_session(session_id)
    rel = resolve_rel(path)
    target = host_path_inside(workspace_dir(session_id), rel)
    if target.is_symlink() or not target.is_file():
        raise Failure("Không tìm thấy file.", 404, "not_found")
    data = await asyncio.to_thread(target.read_bytes)
    return Response(content=data, media_type="application/octet-stream")


@app.get("/v1/sessions/{session_id}/listing", dependencies=[Depends(require_token)])
async def listing(session_id: str, path: str = "") -> dict[str, Any]:
    check_session(session_id)
    session_dir = workspace_dir(session_id)
    if not session_dir.exists():
        return {"files": [], "used_kb": 0}
    rel = resolve_rel(path) if path else None
    base = host_path_inside(session_dir, rel) if rel else session_dir
    entries: list[dict[str, Any]] = []
    used = 0
    for root, dirs, files in os.walk(base, followlinks=False):
        for name in dirs:
            target = Path(root) / name
            if target.is_symlink():
                continue
            st = target.stat()
            entries.append({"rel_path": str(target.relative_to(session_dir)), "size": 0,
                            "mtime": int(st.st_mtime), "type": "dir"})
        for name in files:
            target = Path(root) / name
            if target.is_symlink():
                continue
            st = target.stat()
            used += st.st_size
            entries.append({"rel_path": str(target.relative_to(session_dir)), "size": st.st_size,
                            "mtime": int(st.st_mtime), "type": "file"})
        if len(entries) > 5_000:
            break
    return {"files": entries, "used_kb": used // 1024}


def _session_uid(session_id: str) -> str:
    meta = read_meta(session_id)
    if meta.get("uid"):
        return str(meta["uid"])
    container = sandbox_container(session_id)
    if container is not None:
        return container.labels.get("agentstudio.uid", "0")
    return "0"


@app.get("/v1/orphans", dependencies=[Depends(require_token)])
async def orphans() -> dict[str, Any]:
    """Sandbox containers and workspace directories with no live session."""
    items: list[dict[str, Any]] = []
    for container in running_sandboxes():
        sid = (container.labels or {}).get("agentstudio.session", "")
        items.append({"session_id": sid, "kind": "container", "state": container.status,
                      "idle_s": round(idle_seconds(sid), 1)})
    if WORKSPACES.exists():
        for entry in WORKSPACES.iterdir():
            if entry.is_dir() and SESSION_RE.match(entry.name):
                items.append({"session_id": entry.name, "kind": "workspace",
                              "bytes": dir_bytes(entry), "idle_s": round(idle_seconds(entry.name), 1)})
            elif entry.name.endswith(".meta.json"):
                # A record whose tree is already gone: it was written beside the workspace,
                # so nothing removed it. Reporting it here lets the worker's orphan sweep
                # delete it through the same destroy() path that now unlinks it.
                sid = entry.name[: -len(".meta.json")]
                if SESSION_RE.match(sid) and not (WORKSPACES / sid).exists():
                    items.append({"session_id": sid, "kind": "meta",
                                  "bytes": entry.stat().st_size,
                                  "idle_s": round(idle_seconds(sid), 1)})
    return {"orphans": items}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=9000, log_level="info")
