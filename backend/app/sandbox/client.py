"""Backend-side client for the trusted Sandbox Manager service."""
from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any

import httpx


class SandboxError(RuntimeError):
    def __init__(self, message: str, *, status: int = 500, code: str = "sandbox_error") -> None:
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    truncated: bool
    duration_ms: int

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


class SandboxClient:
    def __init__(self, base_url: str, token: str, client: httpx.AsyncClient) -> None:
        self._base = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"}
        self._http = client

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        try:
            resp = await self._http.request(method, f"{self._base}{path}",
                                            headers=self._headers, timeout=kw.pop("timeout", 120.0), **kw)
        except httpx.HTTPError as exc:
            raise SandboxError(f"Sandbox Manager không phản hồi: {exc}") from exc
        if resp.status_code >= 400:
            try:
                detail = resp.json()
                message = detail.get("error", {}).get("message", resp.text[:200])
                code = detail.get("error", {}).get("code", "sandbox_error")
            except Exception:
                message, code = resp.text[:200], "sandbox_error"
            raise SandboxError(message, status=resp.status_code, code=code)
        if not resp.content:
            return {}
        return resp.json()

    async def health(self) -> dict[str, Any]:
        return await self._call("GET", "/v1/health", timeout=10.0)

    async def capacity(self) -> dict[str, Any]:
        return await self._call("GET", "/v1/capacity", timeout=10.0)

    async def ensure(self, session_id: str, uid: int, limits: dict[str, Any]) -> dict[str, Any]:
        return await self._call("POST", f"/v1/sessions/{session_id}", json={
            "uid": uid,
            "memory_mb": limits["memory_mb"],
            "cpu": limits["cpu"],
            "pids": limits["pids"],
            "workspace_mb": limits["workspace_mb"],
        })

    async def exec_tool(self, session_id: str, argv: list[str], timeout_s: int,
                        stdin: bytes | None = None) -> ExecResult:
        payload = {
            "argv": argv,
            "timeout_s": timeout_s,
            "stdin_b64": base64.b64encode(stdin).decode() if stdin else "",
        }
        data = await self._call("POST", f"/v1/sessions/{session_id}/exec", json=payload,
                                timeout=float(timeout_s) + 30)
        return ExecResult(
            exit_code=int(data.get("exit_code", -1)),
            stdout=base64.b64decode(data.get("stdout_b64", "") or "").decode("utf-8", "replace"),
            stderr=base64.b64decode(data.get("stderr_b64", "") or "").decode("utf-8", "replace"),
            timed_out=bool(data.get("timed_out")),
            truncated=bool(data.get("truncated")),
            duration_ms=int(data.get("duration_ms", 0)),
        )

    async def write(self, session_id: str, rel_path: str, data: bytes) -> dict[str, Any]:
        return await self._call(
            "POST", f"/v1/sessions/{session_id}/files/write",
            params={"path": rel_path}, content=data, timeout=90.0,
        )

    async def read(self, session_id: str, rel_path: str) -> bytes:
        try:
            resp = await self._http.get(
                f"{self._base}/v1/sessions/{session_id}/files/read",
                params={"path": rel_path}, headers=self._headers, timeout=90.0,
            )
        except httpx.HTTPError as exc:
            raise SandboxError(f"Không đọc được file: {exc}") from exc
        if resp.status_code >= 400:
            raise SandboxError("Không tìm thấy file trong workspace.", status=resp.status_code)
        return resp.content

    async def listing(self, session_id: str, path: str = "") -> dict[str, Any]:
        return await self._call("GET", f"/v1/sessions/{session_id}/listing",
                                params={"path": path}, timeout=30.0)

    async def stats(self, session_id: str) -> dict[str, Any]:
        return await self._call("GET", f"/v1/sessions/{session_id}", timeout=15.0)

    async def stop(self, session_id: str) -> dict[str, Any]:
        return await self._call("POST", f"/v1/sessions/{session_id}/stop", timeout=60.0)

    async def destroy(self, session_id: str) -> dict[str, Any]:
        return await self._call("DELETE", f"/v1/sessions/{session_id}", timeout=120.0)

    async def cancel_running(self, session_id: str) -> dict[str, Any]:
        return await self._call("POST", f"/v1/sessions/{session_id}/cancel", timeout=30.0)

    async def orphans(self, known_session_ids: list[str]) -> list[dict[str, Any]]:
        data = await self._call("GET", "/v1/orphans", timeout=30.0)
        items = data.get("orphans", [])
        return [item for item in items if item.get("session_id") not in set(known_session_ids)]
