"""账号相关的、会被多处复用的操作。调用方负责提交事务。"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audit
from app.core.security import hash_password
from app.models import RefreshToken, User


def revoke_refresh_tokens(db: Session, user_id: int) -> None:
    """让某人的所有登录失效。改密码、重置密码、停用账号时都要调用。"""
    now = datetime.now(UTC)
    pending = select(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
    for row in db.scalars(pending):
        row.revoked_at = now


def change_password(
    db: Session, user: User, new_password: str, *, actor_id: int, action: str, ip: str | None = None
) -> None:
    """改密码并让已有登录全部失效，同时写一条审计。

    自己改的：清掉“必须改密码”标记。管理员重置的：标记置为真，下次登录先改密码。
    """
    user.password_hash = hash_password(new_password)
    user.must_change_password = actor_id != user.id
    revoke_refresh_tokens(db, user.id)
    audit(db, actor_id, action, "user", user.id, ip=ip)
