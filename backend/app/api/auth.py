"""登录、续期、退出、改密码。访问令牌 15 分钟；刷新令牌放 HttpOnly Cookie，每次续期都换新的，旧的作废。"""

import math
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Request, Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.deps import DB, CurrentUser
from app.audit import client_ip
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import (
    DUMMY_HASH,
    hash_token,
    issue_access_token,
    new_refresh_token,
    verify_password,
)
from app.models import RefreshToken, User
from app.schemas.auth import ChangePasswordRequest, LoginRequest, LoginResponse
from app.schemas.user import UserPublic
from app.services import accounts

router = APIRouter(prefix="/auth", tags=["认证"])
COOKIE_PATH = "/api/v1/auth"

# 登录失败计数。单个后端进程内有效，重启即清零（生产环境只有一个接口进程，够用）。
# 两个维度各记一份：
#   user:<账号>@<来源 IP>  同一个来源对着同一个账号反复试，锁这一对。换个来源不受影响，
#                         所以别人知道账号名也锁不死某个员工
#   ip:<来源 IP>           同一个来源换着账号试，锁这个来源
_failures: dict[str, deque[float]] = defaultdict(deque)
# 记着的键超过这个数，就把窗口外的旧记录清掉：有人换着账号名反复试错时，这张表不能一直涨
MAX_TRACKED = 1000


def _sweep_stale() -> None:
    if len(_failures) <= MAX_TRACKED:
        return
    now, window = time.monotonic(), get_settings().login_lock_minutes * 60
    for key in [key for key, queue in _failures.items() if not queue or now - queue[-1] > window]:
        del _failures[key]


def _locked_for(key: str, limit: int, window: float, now: float) -> int:
    """还要锁定多少秒，0 表示没有锁定。"""
    queue = _failures[key]
    while queue and now - queue[0] > window:
        queue.popleft()
    if len(queue) < limit:
        return 0
    return max(1, math.ceil(window - (now - queue[0])))


def _issue_tokens(db: Session, user: User, response: Response) -> LoginResponse:
    settings = get_settings()
    token = new_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    db.commit()
    response.set_cookie(
        settings.refresh_cookie_name,
        token,
        max_age=settings.refresh_token_expire_days * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path=COOKIE_PATH,
    )
    return LoginResponse(
        access_token=issue_access_token(user.id, user.role, settings.secret_key, settings.access_token_expire_minutes),
        expires_in=settings.access_token_expire_minutes * 60,
        user=UserPublic.model_validate(user),
    )


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response, db: DB) -> LoginResponse:
    settings = get_settings()
    key = body.username.strip().lower()
    source = client_ip(request) or "-"
    account_key, source_key = f"user:{key}@{source}", f"ip:{source}"
    window, now = settings.login_lock_minutes * 60, time.monotonic()
    _sweep_stale()
    wait = max(
        _locked_for(account_key, settings.login_max_failures, window, now),
        _locked_for(source_key, settings.login_max_failures_per_ip, window, now),
    )
    if wait:
        raise AppError(
            "AUTH_LOCKED", f"尝试次数过多，请 {math.ceil(wait / 60)} 分钟后再试", 429, {"retry_after_seconds": wait}
        )

    user = db.scalar(select(User).where(User.username == key))
    # 用户不存在时也做一次哈希校验，避免从响应时间看出账号是否存在
    ok = verify_password(body.password, user.password_hash if user else DUMMY_HASH)
    if user is None or not user.is_active or not ok:
        _failures[account_key].append(now)
        _failures[source_key].append(now)
        raise AppError("AUTH_FAILED", "账号或密码不正确", 401)
    _failures.pop(account_key, None)  # 来源 IP 的计数留着：登录成功不能替别人把试错记录清掉
    return _issue_tokens(db, user, response)


@router.post("/refresh")
def refresh(request: Request, response: Response, db: DB) -> LoginResponse:
    settings = get_settings()
    token = request.cookies.get(settings.refresh_cookie_name)
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(token))) if token else None
    now = datetime.now(UTC)
    if row is None or row.expires_at <= now:
        raise AppError("AUTH_FAILED", "登录已过期，请重新登录", 401)
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise AppError("AUTH_FAILED", "登录已失效，请重新登录", 401)
    # 旧令牌作废用带条件的更新：两个标签页同时续期，只有一个能换到新令牌，另一个拿到 401 重新登录
    claimed = db.execute(
        update(RefreshToken).where(RefreshToken.id == row.id, RefreshToken.revoked_at.is_(None)).values(revoked_at=now)
    ).rowcount
    if not claimed:
        raise AppError("AUTH_FAILED", "登录已过期，请重新登录", 401)
    return _issue_tokens(db, user, response)


@router.post("/logout")
def logout(request: Request, response: Response, db: DB) -> dict:
    settings = get_settings()
    token = request.cookies.get(settings.refresh_cookie_name)
    if token:
        row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(token)))
        if row and row.revoked_at is None:
            row.revoked_at = datetime.now(UTC)
            db.commit()
    response.delete_cookie(settings.refresh_cookie_name, path=COOKIE_PATH)
    return {"ok": True}


@router.get("/me")
def me(user: CurrentUser) -> UserPublic:
    return UserPublic.model_validate(user)


@router.post("/change-password")
def change_password(
    body: ChangePasswordRequest, request: Request, response: Response, db: DB, user: CurrentUser
) -> dict:
    if not verify_password(body.old_password, user.password_hash):
        raise AppError("AUTH_FAILED", "原密码不正确", 400)
    if body.old_password == body.new_password:
        raise AppError("VALIDATION_FAILED", "新密码不能和原密码相同", 400)
    accounts.change_password(
        db, user, body.new_password, actor_id=user.id, action="user.change_password", ip=client_ip(request)
    )
    db.commit()
    response.delete_cookie(get_settings().refresh_cookie_name, path=COOKIE_PATH)
    return {"ok": True}
