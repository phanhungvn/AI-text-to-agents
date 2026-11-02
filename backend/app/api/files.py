"""File upload, listing, inline read and signed download links.

Files never leave the host through a public path: every byte goes through the
Sandbox Manager, and every request is checked for ownership, TTL and (for share
links) a signature bound to one session and one path.
"""
from __future__ import annotations

import posixpath
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import (APIRouter, Depends, File, Form, HTTPException, Request, Response,
                     UploadFile)

from app.models import ChatSession, User
from app.sandbox.client import SandboxClient, SandboxError
from app.security import audit
from app.security.deps import (
    DB, csrf_protect, current_user, effective_limits, get_redis, get_sandbox, load_active_session,
    principal_from_request,
)
from app.security.paths import UPLOAD_BLOCKED_EXT, PathError, normalize
from app.security.tokens import TokenError, sign_download_token, verify_download_token
from app.sessions import lifecycle
from app.tools.executor import ToolExecutor

session_router = APIRouter(prefix="/api/sessions", tags=["files"])
token_router = APIRouter(prefix="/api/dl", tags=["files"])

INLINE_TYPES = {"text/plain", "text/csv", "text/markdown", "application/json",
                "image/png", "image/jpeg", "application/pdf"}


def _safe_upload_name(raw: str) -> str:
    name = posixpath.basename((raw or "").replace("\\", "/")).strip()
    if not name:
        raise HTTPException(status_code=400, detail={"code": "bad_filename",
                                                    "message": "Tên file không hợp lệ."})
    try:
        wp = normalize(f"inputs/{name}")
    except PathError as exc:
        raise HTTPException(status_code=400, detail={"code": "bad_filename",
                                                    "message": str(exc)}) from exc
    if any(wp.rel.lower().endswith(ext) for ext in UPLOAD_BLOCKED_EXT):
        raise HTTPException(status_code=415, detail={
            "code": "unsupported_type",
            "message": "Định dạng file này không được chấp nhận làm dữ liệu đầu vào."})
    return wp.rel


async def _ensure_workspace(session: ChatSession, sandbox: SandboxClient, db: DB,
                            user: User) -> None:
    # Same layered limits the chat turn uses, so a sandbox created from an upload is
    # built with the size the user's plan actually pays for.
    limits = await effective_limits(db, user)
    try:
        await ToolExecutor(sandbox, limits).ensure_sandbox(session, db)
    except SandboxError as exc:
        if exc.code in {"capacity_full", "no_capacity"}:
            raise HTTPException(status_code=503, detail={"code": "capacity_full",
                                                        "message": str(exc)}) from exc
        raise HTTPException(status_code=502, detail={"code": "sandbox_error",
                                                    "message": str(exc)}) from exc


def _checked_path(raw: str) -> str:
    try:
        return normalize(raw).rel
    except PathError as exc:
        raise HTTPException(status_code=403, detail={"code": "path_not_allowed",
                                                    "message": str(exc)}) from exc


async def _read(sandbox: SandboxClient, session: ChatSession, rel: str) -> bytes:
    if session.sandbox_id is None:
        raise HTTPException(status_code=410, detail={"code": "session_expired",
                                                    "message": lifecycle.EXPIRED_MESSAGE})
    try:
        return await sandbox.read(session.id, rel)
    except SandboxError as exc:
        status = exc.status if exc.status in (404, 410, 507) else 404
        raise HTTPException(status_code=status, detail={"code": "not_found",
                                                       "message": str(exc)}) from exc


def _respond(rel_path: str, data: bytes, disposition: str) -> Response:
    name = quote(posixpath.basename(rel_path))
    return Response(
        content=data, media_type=_mime(rel_path),
        headers={"Content-Disposition": f"{disposition}; filename*=UTF-8''{name}",
                 "Cache-Control": "no-store"},
    )


@session_router.post("/{session_id}/files", status_code=201)
async def upload(
    request: Request,
    session_id: str,
    user: Annotated[User, Depends(csrf_protect)],
    db: DB,
    sandbox: Annotated[SandboxClient, Depends(get_sandbox)],
    file: Annotated[UploadFile, File()],
    rel_path: Annotated[str, Form()] = "",
) -> dict[str, Any]:
    session = await load_active_session(session_id, user, db)
    limits = await effective_limits(db, user)
    # The name travels with the multipart part, the way every HTTP client sends a file;
    # a separate filename field would silently be empty for anything but this UI.
    data = await file.read()
    max_bytes = int(limits["max_upload_mb"]) * 1024 * 1024
    if not data:
        raise HTTPException(status_code=400, detail={"code": "empty_file", "message": "File rỗng."})
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail={
            "code": "too_large", "message": f"File vượt quá {limits['max_upload_mb']} MB."})

    target = _safe_upload_name(rel_path or file.filename or "")
    await _ensure_workspace(session, sandbox, db, user)
    try:
        result = await sandbox.write(session.id, target, data)
    except SandboxError as exc:
        if exc.code == "workspace_full":
            raise HTTPException(status_code=409, detail={"code": "workspace_full",
                                                        "message": str(exc)}) from exc
        raise HTTPException(status_code=exc.status if exc.status == 413 else 502,
                            detail={"code": "sandbox_error", "message": str(exc)}) from exc

    session.last_used_at = lifecycle.utcnow()
    await db.commit()
    await audit.record(db, "file_uploaded", user_id=user.id, session_id=session.id,
                       ip=audit.client_ip(request),
                       detail={"path": target, "size": result.get("size", len(data))})
    return {"file": {"rel_path": target, "size": result.get("size", len(data)),
                     "mime": _mime(target)}}


@session_router.get("/{session_id}/files")
async def list_files(session_id: str, user: Annotated[User, Depends(current_user)], db: DB,
                     sandbox: Annotated[SandboxClient, Depends(get_sandbox)],
                     path: str = "") -> dict[str, Any]:
    session = await load_active_session(session_id, user, db)
    limits = await effective_limits(db, user)
    quota_kb = int(limits["workspace_mb"]) * 1024
    if not session.sandbox_id:
        return {"files": [], "used_kb": 0, "quota_kb": quota_kb}
    try:
        listing = await sandbox.listing(session.id, path)
    except SandboxError as exc:
        raise HTTPException(status_code=502, detail={"code": "sandbox_error",
                                                   "message": str(exc)}) from exc
    return {
        "files": [{"rel_path": item["rel_path"], "size": item["size"], "mtime": item["mtime"],
                   "type": item.get("type", "file")} for item in listing.get("files", [])][:2_000],
        "used_kb": listing.get("used_kb", 0),
        "quota_kb": quota_kb,
    }


@session_router.get("/{session_id}/files/content")
async def file_content(session_id: str, path: str, request: Request,
                       user: Annotated[User, Depends(current_user)], db: DB,
                       sandbox: Annotated[SandboxClient, Depends(get_sandbox)]) -> Response:
    session = await load_active_session(session_id, user, db)
    rel = _checked_path(path)
    data = await _read(sandbox, session, rel)
    await audit.record(db, "file_read", user_id=user.id, session_id=session.id,
                       ip=audit.client_ip(request), detail={"path": rel, "size": len(data)})
    disposition = "inline" if _mime(rel) in INLINE_TYPES else "attachment"
    return _respond(rel, data, disposition)


@session_router.get("/{session_id}/download-token")
async def make_download_token(session_id: str, path: str,
                              user: Annotated[User, Depends(current_user)], db: DB,
                              sandbox: Annotated[SandboxClient, Depends(get_sandbox)]) -> dict[str, Any]:
    session = await load_active_session(session_id, user, db)
    rel = _checked_path(path)
    if not session.sandbox_id:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                    "message": "File không còn tồn tại."})
    await _read(sandbox, session, rel)
    token = sign_download_token(session.id, rel, user.id, int(session.expires_at.timestamp()))
    return {"url": f"/api/dl/{token}", "expires_at": session.expires_at.isoformat(),
            "filename": posixpath.basename(rel)}


@token_router.get("/{token}")
async def download_by_token(token: str, request: Request, db: DB,
                            sandbox: Annotated[SandboxClient, Depends(get_sandbox)],
                            redis: Annotated[Any, Depends(get_redis)]) -> Response:
    try:
        claims = verify_download_token(token)
    except TokenError:
        raise HTTPException(status_code=403, detail={"code": "path_not_allowed",
                                                    "message": "Link tải không hợp lệ."}) from None
    session_id = str(claims.get("sid", ""))
    rel = _checked_path(str(claims.get("path", "")))
    caller = principal_from_request(request)
    if caller is not None and caller.user_id != str(claims.get("sub", "")):
        # A leaked link must not be replayable from someone else's account.
        raise HTTPException(status_code=403, detail={
            "code": "forbidden", "message": "Link tải không thuộc về tài khoản của bạn."})
    session = await db.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                    "message": "Phiên không còn tồn tại."})
    if session.status != "ACTIVE" or await lifecycle.download_revoked(redis, session_id):
        raise HTTPException(status_code=410, detail={"code": "session_expired",
                                                    "message": lifecycle.EXPIRED_MESSAGE})
    data = await _read(sandbox, session, rel)
    await audit.record(db, "file_downloaded", user_id=str(claims.get("sub", "")),
                       session_id=session_id, ip=audit.client_ip(request),
                       detail={"path": rel, "size": len(data), "via": "token"})
    return _respond(rel, data, "attachment")


MIME_BY_EXT = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".zip": "application/zip", ".png": "image/png", ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg", ".svg": "image/svg+xml", ".txt": "text/plain",
    ".md": "text/markdown", ".csv": "text/csv", ".json": "application/json",
    ".py": "text/x-python", ".js": "text/javascript", ".log": "text/plain",
}


def _mime(rel_path: str) -> str:
    lowered = rel_path.lower()
    for ext, mime in MIME_BY_EXT.items():
        if lowered.endswith(ext):
            return mime
    return "application/octet-stream"
