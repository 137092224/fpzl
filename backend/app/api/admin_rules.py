"""后台的规则配置：财务和管理员能看、能改。规则的含义、默认值和校验都在 services/rules.py，这里只做转发。"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import DB, require_roles
from app.audit import client_ip
from app.models import SettingRule, User
from app.schemas.common import PageResult
from app.services import rules

router = APIRouter(prefix="/admin/rules", tags=["后台·规则"])
Finance = Annotated[User, require_roles("finance")]


class RulePublic(BaseModel):
    key: str
    value: dict
    description: str
    updated_by: int | None = None  # 还没改过的规则没有修改人，值是默认值
    updated_by_name: str | None = None
    updated_at: datetime | None = None


@router.get("")
def list_rules(db: DB, _: Finance) -> PageResult[RulePublic]:
    """全部规则。还没改过的键也给出来（默认值），页面上不用再写一份默认值。"""
    rows = {row.key: row for row in db.scalars(select(SettingRule))}
    editor_ids = [row.updated_by for row in rows.values()]
    names = dict(db.execute(select(User.id, User.name).where(User.id.in_(editor_ids))).all()) if editor_ids else {}
    items = [
        RulePublic(
            key=key,
            value=rows[key].value if key in rows else default,
            description=description,
            updated_by=rows[key].updated_by if key in rows else None,
            updated_by_name=names.get(rows[key].updated_by) if key in rows else None,
            updated_at=rows[key].updated_at if key in rows else None,
        )
        for key, (default, description) in rules.DEFAULT_RULES.items()
    ]
    return PageResult[RulePublic](items=items, total=len(items))


@router.put("/{key}")
def set_rule(key: str, body: dict, request: Request, db: DB, actor: Finance) -> RulePublic:
    """整个替换一条规则的值。请求体就是这条规则的值，结构和取值范围见 docs/03-数据模型.md 第 6 节。"""
    row = rules.set_rule(db, key, body, actor.id, client_ip(request))
    db.commit()
    return RulePublic(
        key=key,
        value=row.value,
        description=row.description,
        updated_by=actor.id,
        updated_by_name=actor.name,
        updated_at=row.updated_at,
    )
