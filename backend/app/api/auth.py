"""Authentication endpoints: login, logout, current user."""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from app.config import settings
from app.models import User
from app.security import audit
from app.security.deps import DB, current_user, effective_limits, get_redis, principal_from_request
from app.security.passwords import verify_password
from app.security.ratelimit import RateLimiter
from app.security.tokens import (
    SESSION_HOURS, csrf_token_for, issue_session_token, revoke_key, verify_csrf,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

SESSION_COOKIE = "studio_session"
CSRF_COOKIE = "studio_csrf"


class LoginBody(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


def _is_https(request: Request) -> bool:
    """Uvicorn rewrites the scope scheme from the proxy header, so trust that."""
    return request.scope.get("scheme") == "https"


def _set_session_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE, value=token, max_age=SESSION_HOURS * 3600,
        httponly=True, samesite="Lax", secure=_is_https(request), path="/",
    )


def _set_csrf_cookie(response: Response, request: Request, user_id: str) -> None:
    response.set_cookie(
        key=CSRF_COOKIE, value=csrf_token_for(user_id), max_age=SESSION_HOURS * 3600,
        httponly=False, samesite="Lax", secure=_is_https(request), path="/",
    )


def _clear_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


def user_view(user: User) -> dict[str, Any]:
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role}


@router.post("/login")
async def login(body: LoginBody, request: Request, response: Response, db: DB,
                redis: Annotated[Any, Depends(get_redis)]) -> dict[str, Any]:
    limiter = RateLimiter(redis, db)
    email = body.email.lower()
    allowed, retry_after = await limiter.hit(f"login|{email}|{audit.client_ip(request)}",
                                             settings.login_rate_limit, 300)
    if not allowed:
        await audit.record(db, "login_rate_limited", ip=audit.client_ip(request),
                           detail={"email_domain": email.split("@")[-1][:60]})
        raise HTTPException(status_code=429, detail={
            "code": "rate_limited", "retry_after": retry_after,
            "message": "Bạn thử đăng nhập quá nhiều lần. Hãy chờ một chút."})

    user = await db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(body.password, user.password_hash):
        await audit.record(db, "login_failed", ip=audit.client_ip(request),
                           detail={"email": email[:120]})
        raise HTTPException(status_code=401, detail={"code": "invalid_credentials",
                                                    "message": "Email hoặc mật khẩu không đúng."})
    if not user.is_active:
        raise HTTPException(status_code=403, detail={"code": "account_disabled",
                                                    "message": "Tài khoản đã bị khoá."})

    token = issue_session_token(user.id, user.role)
    _set_session_cookie(response, request, token)
    _set_csrf_cookie(response, request, user.id)
    await audit.record(db, "login_success", user_id=user.id, ip=audit.client_ip(request))
    return {"user": user_view(user)}


@router.post("/logout")
async def logout(request: Request, response: Response, db: DB,
                 user: Annotated[User, Depends(current_user)],
                 redis: Annotated[Any, Depends(get_redis)]) -> dict[str, Any]:
    principal = principal_from_request(request)
    if principal is not None:
        try:
            await redis.setex(revoke_key(principal.user_id, principal.jti), SESSION_HOURS * 3600, "1")
        except Exception:  # noqa: BLE001 - the cookie is cleared regardless
            pass
    _clear_cookies(response)
    await audit.record(db, "logout", user_id=user.id, ip=audit.client_ip(request))
    return {"ok": True}


@router.get("/me")
async def me(
    request: Request,
    user: Annotated[User, Depends(current_user)],
    db: DB,
) -> dict[str, Any]:
    principal = principal_from_request(request)
    token = csrf_token_for(user.id) if principal else ""
    if principal and not verify_csrf(principal.user_id, request.cookies.get(CSRF_COOKIE, "")):
        # Self-heal a missing CSRF cookie without issuing a new session.
        token = csrf_token_for(user.id)
    return {"user": user_view(user), "csrf_token": token,
            "limits": await effective_limits(db, user)}

