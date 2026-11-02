"""Execute a policy-approved tool call inside this session's sandbox.

The executor is the only place that talks to the Sandbox Manager on behalf of a
chat session. It never builds a shell string: arguments travel as base64 stdin to
the sandbox CLI, which is the single permitted entry point inside the container.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Artifact, ChatSession, ToolRun, new_id, utcnow
from app.sandbox.client import ExecResult, SandboxClient, SandboxError
from app.security import audit
from app.security.paths import PathError, normalize
from app.tools.spec import TOOL_SPECS

CLI_ARGV = ["/usr/local/bin/python3", "/opt/agenttools/cli.py"]
MAX_OBSERVATION_CHARS = 12_000
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@dataclass
class Outcome:
    status: str  # success | failed | denied | timeout | cancelled | error
    message: str = ""
    observation: str = ""
    artifacts: list[str] = field(default_factory=list)
    artifact_info: list[dict[str, Any]] = field(default_factory=list)
    exit_code: int | None = None
    duration_ms: int = 0
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "success"


def clean_text(value: str, limit: int = MAX_OBSERVATION_CHARS) -> str:
    """Strip control characters and bound length before text reaches the model."""
    text = _CONTROL_RE.sub("", value.replace("\r", ""))
    if len(text) > limit:
        text = text[:limit] + f"\n… (đã cắt {len(text) - limit} ký tự)"
    return text


class ToolExecutor:
    def __init__(self, sandbox: SandboxClient, limits: dict[str, Any]) -> None:
        self._sandbox = sandbox
        self._limits = limits

    # ------------------------------------------------------------------ sandbox
    async def ensure_sandbox(self, session: ChatSession, db: AsyncSession) -> None:
        """Lazy creation: the sandbox appears when the session first needs a tool.

        The per-account sandbox quota is enforced here rather than in the agent loop so
        that an upload into a second session is held to the same limit as a chat turn.
        """
        newly_held = session.sandbox_id != session.id
        if newly_held:
            cap = int(self._limits.get("max_concurrent_sandboxes", 2))
            held = int(await db.scalar(
                select(func.count(ChatSession.id)).where(
                    ChatSession.owner_id == session.owner_id,
                    ChatSession.sandbox_id.is_not(None),
                    ChatSession.status == "ACTIVE",
                    ChatSession.expires_at > utcnow(),
                    ChatSession.id != session.id)
            ) or 0)
            if held >= cap:
                raise SandboxError(
                    f"Tài khoản đã có {held} sandbox đang chạy (giới hạn {cap}).",
                    status=503, code="no_capacity")
            session.sandbox_id = session.id
        await self._sandbox.ensure(session.id, session.sandbox_uid, self._limits)
        if newly_held:
            # A chat turn runs on its own AsyncSession while `session` came from the
            # request that started it, so the instance is detached there and mutating
            # it never reaches this session's flush. Writing the column directly is what
            # keeps the container, the quota count and the download links in sync.
            await db.execute(update(ChatSession).where(ChatSession.id == session.id)
                             .values(sandbox_id=session.id))
        await db.commit()

    async def describe(self, session: ChatSession, paths: list[str]) -> list[dict[str, Any]]:
        """Size/mime metadata for artifact paths a run mentioned, for the UI and history.

        Only files the workspace really contains are returned. The model's claim is a
        request, never evidence: an answer that names a file no tool produced must show
        zero artefacts rather than a phantom download button.
        """
        wanted = _artifact_paths(paths)
        if not wanted:
            return []
        if not session.sandbox_id:
            return []
        try:
            listing = await self._sandbox.listing(session.id)
        except SandboxError:
            return []
        sizes = {item["rel_path"]: item for item in listing.get("files", []) if "rel_path" in item}
        return [{"rel_path": rel, "size": int((sizes.get(rel) or {}).get("size", 0)),
                 "mime": _mime(rel)} for rel in wanted if rel in sizes]

    async def workspace_files(self, session: ChatSession) -> list[dict[str, Any]]:
        """Compact, host-path-free view of the session workspace for the model."""
        if not session.sandbox_id:
            return []
        try:
            listing = await self._sandbox.listing(session.id)
        except SandboxError:
            return []
        return [{"path": item["rel_path"], "size": item.get("size", 0),
                 "type": item.get("type", "file")}
                for item in listing.get("files", [])
                if item.get("rel_path", "").startswith(("inputs/", "outputs/"))][:40]

    async def sandbox_state(self, session: ChatSession) -> dict[str, Any]:
        try:
            return await self._sandbox.stats(session.id)
        except SandboxError:
            return {"state": "none", "disk_kb": 0, "stats": {}}

    # --------------------------------------------------------------------- exec
    async def execute(
        self,
        session: ChatSession,
        db: AsyncSession,
        *,
        call_id: str,
        tool: str,
        arguments: dict[str, Any],
        step: int,
        user_id: str,
        ip: str = "",
        cancelled: Callable[[], bool] | None = None,
    ) -> Outcome:
        spec = TOOL_SPECS[tool]
        run = ToolRun(
            id=new_id(), session_id=session.id, call_id=call_id, tool=tool, step=step,
            arguments=_safe_arguments(arguments), status="running", policy_decision="allow",
        )
        db.add(run)
        await db.commit()

        if cancelled and cancelled():
            return await self._finish(run, db, Outcome(status="cancelled", error="Đã huỷ thao tác."))

        timeout_s = self._timeout_for(tool, arguments)
        try:
            await self.ensure_sandbox(session, db)
            if cancelled and cancelled():
                return await self._finish(run, db, Outcome(status="cancelled", error="Đã huỷ thao tác."))
            result = await self._sandbox.exec_tool(
                session.id, CLI_ARGV + [tool, "-"], timeout_s,
                stdin=json.dumps(arguments, ensure_ascii=False).encode(),
            )
        except SandboxError as exc:
            run.status = "error"
            run.stderr = clean_text(str(exc), 4_000)
            await audit.record(db, "sandbox_error", user_id=user_id, session_id=session.id,
                               ip=ip, detail={"tool": tool, "code": exc.code})
            return await self._finish(run, db, Outcome(status="error", error=str(exc)))
        except Exception as exc:  # noqa: BLE001 - never let a tool crash the run loop
            run.status = "error"
            return await self._finish(run, db, Outcome(status="error", error=f"{type(exc).__name__}: {exc}"[:400]))

        run.exit_code = result.exit_code
        run.duration_ms = result.duration_ms
        run.stdout = clean_text(result.stdout, 60_000)
        run.stderr = clean_text(result.stderr, 20_000)

        if result.timed_out:
            outcome = Outcome(
                status="timeout", exit_code=result.exit_code, duration_ms=result.duration_ms,
                error=f"Lệnh vượt quá giới hạn {timeout_s} giây và đã bị dừng.",
                observation=json.dumps({"ok": False, "error": "timeout",
                                       "stderr": clean_text(result.stderr, 2_000)}),
            )
            return await self._finish(run, db, outcome)

        payload = _parse_cli_json(result)
        if payload is None:
            await audit.record(db, "tool_protocol_error", user_id=user_id, session_id=session.id,
                               ip=ip, detail={"tool": tool})
            outcome = Outcome(
                status="failed", exit_code=result.exit_code, duration_ms=result.duration_ms,
                error="Công cụ trả về kết quả không hợp lệ.",
                observation=json.dumps({"ok": False, "error": "invalid_tool_output",
                                       "output": clean_text(result.stdout, 3_000)}),
            )
            return await self._finish(run, db, outcome)

        succeeded = bool(payload.get("ok")) and result.exit_code == 0
        artifacts = _artifact_paths(payload.get("artifacts"))
        outcome = Outcome(
            status="success" if succeeded else "failed",
            message=str(payload.get("message", ""))[:1_000],
            exit_code=result.exit_code,
            duration_ms=result.duration_ms,
            artifacts=artifacts,
            error="" if succeeded else clean_text(str(payload.get("error") or payload.get("message")
                                                    or "Công cụ báo lỗi"), 2_000),
            observation=clean_text(json.dumps(_bounded(payload), ensure_ascii=False)),
        )
        if artifacts:
            outcome.artifact_info = await self._register_artifacts(
                session, db, run.id, artifacts, spec.writes)
        return await self._finish(run, db, outcome)

    # ------------------------------------------------------------------ helpers
    def _timeout_for(self, tool: str, arguments: dict[str, Any]) -> int:
        default = int(self._limits["command_timeout_s"])
        requested = arguments.get("timeout_s")
        if isinstance(requested, int) and tool in {"run_python", "run_javascript", "run_tests"}:
            return max(1, min(max(default, requested), 300))
        if tool == "convert_word_to_pdf":
            return max(default, 150)
        return max(1, min(default, 300))

    async def _finish(self, run: ToolRun, db: AsyncSession, outcome: Outcome) -> Outcome:
        run.status = outcome.status
        run.finished_at = utcnow()
        if outcome.error:
            run.policy_reason = outcome.error[:400]
        db.add(run)
        await db.commit()
        return outcome

    async def _register_artifacts(
        self, session: ChatSession, db: AsyncSession, run_id: str,
        paths: list[str], writes: bool,
    ) -> list[dict[str, Any]]:
        sizes: dict[str, dict[str, Any]] = {}
        try:
            listing = await self._sandbox.listing(session.id)
            sizes = {item["rel_path"]: item for item in listing.get("files", []) if "rel_path" in item}
        except SandboxError:
            listing = None
        info: list[dict[str, Any]] = []
        for rel_path in paths:
            known = sizes.get(rel_path) or {}
            size = int(known.get("size", 0) or 0)
            info.append({"rel_path": rel_path, "size": size, "mime": _mime(rel_path)})
            if writes:
                db.add(Artifact(
                    id=new_id(), session_id=session.id, tool_run_id=run_id, rel_path=rel_path,
                    size=size, mime=_mime(rel_path), created_at=utcnow(),
                ))
        if writes:
            await db.commit()
        return info


def _safe_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    """Store an argument snapshot that cannot be used to replay huge payloads."""
    trimmed: dict[str, Any] = {}
    for key, value in arguments.items():
        if isinstance(value, str) and len(value) > 4_000:
            trimmed[key] = value[:4_000] + "…"
        elif isinstance(value, (dict, list)):
            blob = json.dumps(value, ensure_ascii=False, default=str)
            trimmed[key] = blob[:4_000] + "…" if len(blob) > 4_000 else value
        else:
            trimmed[key] = value
    return trimmed


def _parse_cli_json(result: ExecResult) -> dict[str, Any] | None:
    text = result.stdout.strip()
    if not text:
        return None
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _bounded(payload: dict[str, Any]) -> dict[str, Any]:
    """Keep tool output informative but small enough to feed back to the model."""
    out = {k: v for k, v in payload.items() if k in {"ok", "message", "exit_code", "timed_out",
                                                     "artifacts", "error", "data", "stdout",
                                                     "stderr"}}
    for key in ("stdout", "stderr"):
        if isinstance(out.get(key), str):
            out[key] = clean_text(out[key], 4_000)
    data = out.get("data")
    if isinstance(data, dict):
        slim: dict[str, Any] = {}
        for key, value in data.items():
            if isinstance(value, str):
                slim[key] = clean_text(value, 6_000)
            elif isinstance(value, list):
                slim[key] = value[:80]
            elif isinstance(value, (int, float, bool)) or value is None:
                slim[key] = value
        out["data"] = slim
    if isinstance(out.get("artifacts"), list):
        out["artifacts"] = _artifact_paths(out["artifacts"])
    return out


def _artifact_paths(value: Any) -> list[str]:
    items = value if isinstance(value, list) else []
    safe: list[str] = []
    for item in items:
        if not isinstance(item, str):
            continue
        try:
            safe.append(normalize(item, require_known_root=True).rel)
        except PathError:
            continue
    return safe[:60]


MIME_BY_EXT = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".zip": "application/zip",
    ".py": "text/x-python",
    ".js": "text/javascript",
    ".json": "application/json",
    ".csv": "text/csv",
    ".md": "text/markdown",
    ".txt": "text/plain",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".svg": "image/svg+xml",
}


def _mime(rel_path: str) -> str:
    lowered = rel_path.lower()
    for ext, mime in MIME_BY_EXT.items():
        if lowered.endswith(ext):
            return mime
    return "application/octet-stream"
