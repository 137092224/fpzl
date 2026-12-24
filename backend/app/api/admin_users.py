"""后台的账号管理，仅管理员。"""

from typing import Annotated

from fastapi import APIRouter, Request, status
from sqlalchemy import func, or_, select

from app.api.deps import DB, Page, PageSize, require_roles
from app.audit import audit, client_ip
from app.core.errors import AppError
from app.core.security import hash_password
from app.models import Invoice, User
from app.schemas.common import PageResult
from app.schemas.user import PasswordReset, UserCreate, UserPublic, UserUpdate, UserWithStats
from app.services import accounts
from app.utils.text import escape_like

router = APIRouter(prefix="/admin/users", tags=["后台·用户"])
Admin = Annotated[User, require_roles("admin")]


@router.get("")
def list_users(
    db: DB,
    _: Admin,
    q: str | None = None,
    role: str | None = None,
    is_active: bool | None = None,
    page: Page = 1,
    page_size: PageSize = 50,
) -> PageResult[UserWithStats]:
    # 发票数和账号一起算：按账号分组数一次，比分页之后再逐个去数快
    stmt = select(User, func.count(Invoice.id)).outerjoin(Invoice, Invoice.user_id == User.id).group_by(User.id)
    if q:
        like = "%" + escape_like(q.strip()) + "%"
        stmt = stmt.where(or_(User.username.ilike(like, escape="\\"), User.name.ilike(like, escape="\\")))
    if role:
        stmt = stmt.where(User.role == role)
    if is_active is not None:
        stmt = stmt.where(User.is_active.is_(is_active))
    stmt = stmt.order_by(User.id)
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = db.execute(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    items = [UserWithStats.model_validate(user).model_copy(update={"invoice_count": count}) for user, count in rows]
    return PageResult[UserWithStats](items=items, total=total)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, request: Request, db: DB, admin: Admin) -> UserPublic:
    if db.scalar(select(User.id).where(User.username == body.username)):
        raise AppError("STATE_CONFLICT", f"账号 {body.username} 已存在", 409)
    user = User(
        username=body.username,
        password_hash=hash_password(body.password),
        name=body.name.strip(),
        department=body.department,
        job_title=body.job_title,
        role=body.role,
        storage_quota_bytes=body.storage_quota_bytes,
        must_change_password=True,  # 密码是管理员定的，本人首次登录必须改
    )
    db.add(user)
    db.flush()
    audit(
        db, admin.id, "user.create", "user", user.id, {"username": user.username, "role": user.role}, client_ip(request)
    )
    db.commit()
    return UserPublic.model_validate(user)


def _load_user(db, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise AppError("NOT_FOUND", "账号不存在", 404)
    return user


@router.patch("/{user_id}")
def update_user(user_id: int, body: UserUpdate, request: Request, db: DB, admin: Admin) -> UserPublic:
    user = _load_user(db, user_id)
    changes = body.model_dump(exclude_unset=True)
    if user.id == admin.id:
        if changes.get("is_active") is False:
            raise AppError("VALIDATION_FAILED", "不能停用自己的账号", 400)
        if "role" in changes and changes["role"] != "admin":
            raise AppError("VALIDATION_FAILED", "不能降低自己的角色", 400)
    if "storage_quota_bytes" in changes and changes["storage_quota_bytes"] < user.storage_used_bytes:
        raise AppError("VALIDATION_FAILED", "配额不能低于已用空间", 400)
    before = {k: getattr(user, k) for k in changes}
    for key, value in changes.items():
        setattr(user, key, value)
    if changes.get("is_active") is False:
        accounts.revoke_refresh_tokens(db, user.id)  # 以后再启用，之前的登录也不能续上
    audit(db, admin.id, "user.update", "user", user.id, {"before": before, "after": changes}, client_ip(request))
    db.commit()
    return UserPublic.model_validate(user)


@router.post("/{user_id}/reset-password")
def reset_password(user_id: int, body: PasswordReset, request: Request, db: DB, admin: Admin) -> dict:
    user = _load_user(db, user_id)
    accounts.change_password(
        db, user, body.new_password, actor_id=admin.id, action="user.reset_password", ip=client_ip(request)
    )
    db.commit()
    return {"ok": True}
