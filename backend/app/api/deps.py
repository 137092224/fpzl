"""所有接口共用的依赖：数据库会话、当前用户、角色要求。角色是层级关系：财务包含员工的权限，管理员包含财务的权限。"""

from collections.abc import Callable
from typing import Annotated

import jwt
from fastapi import Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import decode_access_token
from app.db.session import get_db, get_session_factory
from app.models import User

_bearer = HTTPBearer(auto_error=False)
ROLE_RANK = {"employee": 0, "finance": 1, "admin": 2}

DB = Annotated[Session, Depends(get_db)]
SessionFactory = Annotated[Callable[[], Session], Depends(get_session_factory)]
Page = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=200)]
# 必须改密码的用户还能用的接口（都在 /api/v1/auth 下）：看自己的信息、改密码、退出
ALLOWED_WITHOUT_PASSWORD_CHANGE = ("/api/v1/auth/me", "/api/v1/auth/change-password", "/api/v1/auth/logout")


def _authenticate(request: Request, token: str | None, db: Session) -> User:
    if token is None:
        raise AppError("AUTH_FAILED", "未登录", 401)
    try:
        payload = decode_access_token(token, get_settings().secret_key)
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise AppError("AUTH_FAILED", "登录已失效，请重新登录", 401) from None
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise AppError("AUTH_FAILED", "登录已失效，请重新登录", 401)
    if user.must_change_password and request.url.path not in ALLOWED_WITHOUT_PASSWORD_CHANGE:
        raise AppError("PASSWORD_CHANGE_REQUIRED", "请先修改密码，然后再做其他操作", 403)
    return user


def current_user(
    request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)], db: DB
) -> User:
    return _authenticate(request, credentials.credentials if credentials else None, db)


CurrentUser = Annotated[User, Depends(current_user)]


def stream_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    sessions: SessionFactory,
) -> User:
    """给流式接口（进度推送）用：认证用的是一个短会话，查完就关。

    普通接口的会话跟着请求走，响应发完才关；流式接口的响应要发很久，会话一直开着就等于一直占着
    连接池里的一个连接。连接池只有 5+10 个，同时开几个进度窗就会把池占满，别的请求全部排队。
    """
    with sessions() as db:
        user = _authenticate(request, credentials.credentials if credentials else None, db)
        db.expunge(user)  # 会话关掉之后还能读这个对象上已经加载的属性
    return user


StreamUser = Annotated[User, Depends(stream_user)]


def require_roles(minimum: str):
    """用法：user: Annotated[User, require_roles("finance")]。财务和管理员都能通过。"""

    def checker(user: CurrentUser) -> User:
        if ROLE_RANK[user.role] < ROLE_RANK[minimum]:
            raise AppError("FORBIDDEN", "没有权限", 403)
        return user

    return Depends(checker)


def is_finance(user: User) -> bool:
    """财务和管理员能看所有人的发票、替别人处理。"""
    return ROLE_RANK[user.role] >= ROLE_RANK["finance"]


def paginate(db: Session, stmt, page: int, page_size: int) -> dict:
    """返回 {items, total}。stmt 必须是带排序的 select。"""
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    items = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).unique().all()
    return {"items": items, "total": total}
