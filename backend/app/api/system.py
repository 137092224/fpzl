"""系统接口。"""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from app.api.deps import DB, CurrentUser
from app.services import rules

router = APIRouter(tags=["系统"])


@router.get("/health")
def health(db: DB) -> dict:
    """存活检查：能连上数据库才算正常。"""
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


class RuleDefaults(BaseModel):
    """业务规则的非敏感默认值（口径 C3）：全员登录可读，前端 A/B 模式统一读这里，
    不再对普通员工写死默认值。"""

    meal_rate_cents: int
    meal_strategy: Literal["A", "B"]
    travel_rate_cents: int


@router.get("/rules/defaults")
def rule_defaults(db: DB, user: CurrentUser) -> RuleDefaults:
    """全员只读：餐补日标准、餐补策略、差旅补贴日标准。实时读自 settings_rules，
    财务在后台改完立即生效。"""
    strategy = rules.get_rule(db, "meal.default_strategy").get("strategy", "A")
    return RuleDefaults(
        meal_rate_cents=int(rules.get_rule(db, "meal.default_rate").get("cents", 6000)),
        meal_strategy=strategy if strategy in ("A", "B") else "A",
        travel_rate_cents=int(rules.get_rule(db, "allowance.travel").get("default_cents", 10000)),
    )
