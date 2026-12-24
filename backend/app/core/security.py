"""密码哈希和令牌。密码用 Argon2id；访问令牌是 JWT；刷新令牌是随机串，数据库只存它的哈希。"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash

hasher = PasswordHash.recommended()
ALGORITHM = "HS256"
# 用户不存在时也做一次校验，避免从响应时间看出账号是否存在
DUMMY_HASH = hasher.hash("dummy-password-for-timing")


def hash_password(password: str) -> str:
    return hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return hasher.verify(password, password_hash)


def issue_access_token(user_id: int, role: str, secret_key: str, minutes: int) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "role": role,
        "type": "access",
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
    }
    return jwt.encode(payload, secret_key, algorithm=ALGORITHM)


def decode_access_token(token: str, secret_key: str) -> dict:
    """签名、类型或有效期不对都会抛 jwt.PyJWTError。"""
    payload = jwt.decode(token, secret_key, algorithms=[ALGORITHM])
    if payload.get("type") != "access":
        raise jwt.InvalidTokenError("令牌类型不对")
    return payload


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
