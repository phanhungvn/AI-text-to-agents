"""Password hashing (bcrypt) with a hard cost floor."""
from __future__ import annotations

import bcrypt

MIN_COST = 12


def hash_password(password: str) -> str:
    if len(password) < 8:
        raise ValueError("Mật khẩu tối thiểu 8 ký tự.")
    if len(password.encode()) > 72:
        raise ValueError("Mật khẩu tối đa 72 byte.")
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=MIN_COST)).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except (ValueError, TypeError):
        return False
