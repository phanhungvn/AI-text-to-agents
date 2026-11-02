"""Stateless tokens: login session, CSRF binding and file download grants."""
from __future__ import annotations

import hmac
import hashlib
import secrets
import time
from dataclasses import dataclass

import jwt

from app.config import settings

ALGORITHM = "HS256"
SESSION_HOURS = 12


class TokenError(Exception):
    pass


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: str
    jti: str


def issue_session_token(user_id: str, role: str) -> str:
    now = int(time.time())
    # The nonce keeps one sign-in's id distinct from another sign-in made in the same
    # second; without it, logging out of one browser tab revoked the other tab's token.
    jti_seed = hmac.new(
        settings.secret_key.encode(),
        f"jti|{user_id}|{now}|{secrets.token_hex(8)}".encode(), hashlib.sha256
    ).hexdigest()[:16]
    payload = {
        "sub": user_id,
        "role": role,
        "iat": now,
        "exp": now + SESSION_HOURS * 3600,
        "jti": jti_seed,
        "typ": "session",
    }
    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)


def decode_session_token(token: str) -> Principal:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:
        raise TokenError("invalid_session_token") from exc
    if payload.get("typ") != "session" or not payload.get("sub"):
        raise TokenError("invalid_session_token")
    return Principal(user_id=str(payload["sub"]), role=str(payload.get("role", "user")),
                     jti=str(payload.get("jti", "")))


def csrf_token_for(user_id: str) -> str:
    return hmac.new(settings.secret_key.encode(), f"csrf|{user_id}".encode(), hashlib.sha256).hexdigest()


def verify_csrf(user_id: str, candidate: str) -> bool:
    if not candidate:
        return False
    return hmac.compare_digest(csrf_token_for(user_id), candidate)


def sign_download_token(session_id: str, rel_path: str, user_id: str, expires_at: int) -> str:
    payload = {
        "sid": session_id,
        "path": rel_path,
        "sub": user_id,
        "exp": expires_at,
        "typ": "download",
    }
    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)


def verify_download_token(token: str) -> dict[str, object]:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:
        raise TokenError("invalid_download_token") from exc
    if payload.get("typ") != "download":
        raise TokenError("invalid_download_token")
    return payload


def revoke_key(user_id: str, jti: str) -> str:
    return f"revoked|{user_id}|{jti}"
