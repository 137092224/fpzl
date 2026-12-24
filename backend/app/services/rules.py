"""业务规则配置：settings_rules 表的默认值和读写函数。规则含义见 docs/03-数据模型.md 第 6 节。"""

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audit
from app.core.errors import AppError, not_found
from app.models import SettingRule
from app.models.invoice import CATEGORIES
from app.parsing.common import uscc_valid

# 税收分类简称到五大类的映射。前两条来自真实票据（docs/02 第 5 节），其余是初稿，待财务确认后调整
CATEGORY_MAP = [
    {"tax_category": "运输服务", "category": "交通"},
    {"tax_category": "交通运输服务", "category": "交通"},
    {"tax_category": "经营租赁", "name_contains": "通行费", "category": "交通"},
    {"tax_category": "生产生活服务", "name_contains": "餐", "category": "餐饮"},
    {"tax_category": "住宿服务", "category": "住宿"},
    {"tax_category": "餐饮服务", "category": "餐饮"},
    {"tax_category": "旅客运输服务", "category": "交通"},
    {"tax_category": "铁路运输服务", "category": "交通"},
    {"tax_category": "航空运输服务", "category": "交通"},
    {"tax_category": "成品油", "category": "加油"},
    {"tax_category": "石油制品", "category": "加油"},
]

# 票面没有税收分类简称（旧式票、火车票等）时，按项目名称里的关键词兜底
KEYWORD_RULES = [
    {"keyword": "通行费", "category": "交通"},
    {"keyword": "客运", "category": "交通"},
    {"keyword": "出租车", "category": "交通"},
    {"keyword": "住宿", "category": "住宿"},
    {"keyword": "酒店", "category": "住宿"},
    {"keyword": "汽油", "category": "加油"},
    {"keyword": "柴油", "category": "加油"},
    {"keyword": "加油", "category": "加油"},
    {"keyword": "餐饮", "category": "餐饮"},
    {"keyword": "餐费", "category": "餐饮"},
]

DEFAULT_RULES: dict[str, tuple[dict, str]] = {
    "company.info": (
        {"name": "", "tax_no": "", "legacy_tax_nos": []},
        "公司抬头全称和税号，抬头校验用；legacy_tax_nos 是三证合一之前用过的旧税号",
    ),
    "category.map": ({"by_tax_category": CATEGORY_MAP, "by_keyword": KEYWORD_RULES}, "自动分类规则"),
    "meal.default_rate": ({"cents": 6000}, "默认日餐补标准"),
    "meal.default_strategy": ({"strategy": "A"}, "餐饮超额时的默认策略，A 整笔找票，B 标准记餐补加超出找票"),
    "allowance.travel": ({"default_cents": 10000}, "差旅补贴默认日标准"),
    "draft.lock_days": ({"days": 30}, "草稿多少天未提交自动释放发票"),
    "ai.confidence_threshold": ({"percent": 90}, "AI 识别置信度低于此值进待复核"),
    "buyer.other_policy": ({"action": "hold"}, "抬头既不是公司也不是本人时：hold 暂停使用，等财务放行"),
}


def seed(db: Session, actor_id: int) -> int:
    """写入缺失的默认规则，已有的不动。返回新写入的条数。"""
    existing = set(db.scalars(select(SettingRule.key)))
    added = 0
    for key, (value, description) in DEFAULT_RULES.items():
        if key not in existing:
            db.add(SettingRule(key=key, value=value, description=description, updated_by=actor_id))
            added += 1
    return added


def get_rule(db: Session, key: str) -> dict:
    """取一条规则。没配置过的键返回默认值，方便开发期和测试。"""
    row = db.get(SettingRule, key)
    if row is not None:
        return json.loads(json.dumps(row.value))  # JSONB 取出来的是可变对象，复制一份
    if key in DEFAULT_RULES:
        return json.loads(json.dumps(DEFAULT_RULES[key][0]))
    raise not_found(f"规则 {key}")


def set_rule(db: Session, key: str, value: dict, actor_id: int, ip: str | None = None) -> SettingRule:
    """改一条规则。值先按键校验、整理，再写入；无论从接口还是命令行来，走的都是同一套校验。"""
    value = validate_rule(key, value)
    row = db.get(SettingRule, key)
    before = None
    if row is None:
        row = SettingRule(key=key, description=DEFAULT_RULES[key][1], updated_by=actor_id)
        db.add(row)
    else:
        before = json.loads(json.dumps(row.value))
        row.updated_by = actor_id
    row.value = value
    # 规则没有数字编号，实体号固定写 0，键名放在 detail 里
    audit(db, actor_id, "rule.update", "rule", 0, {"key": key, "before": before, "after": value}, ip)
    db.flush()
    return row


# ---------------------------------------------------------------- 校验
# 每个键一个函数：检查类型和取值范围，顺手整理（去掉首尾空格、去掉空的限定项），返回新的字典。
# 读规则的代码（invoice_checks.categorize 等）依赖这里的整理结果，比如 name_contains 要么有值要么没有这个键。


def validate_rule(key: str, value) -> dict:
    """按键校验规则的值，返回整理后的新字典。键不存在是 404；值不合法是 400，detail.error 说明哪一项不对。"""
    if key not in DEFAULT_RULES:
        raise not_found(f"规则 {key}")
    if not isinstance(value, dict):
        raise _invalid(key, "", "规则的值必须是对象")
    return _VALIDATORS[key](key, value)


def _invalid(key: str, where: str, reason: str) -> AppError:
    place = f"{where}：" if where else ""
    return AppError(
        "VALIDATION_FAILED", f"规则 {key} 不合法，{place}{reason}", 400, {"key": key, "error": f"{place}{reason}"}
    )


def _object(key: str, value, where: str) -> dict:
    if not isinstance(value, dict):
        raise _invalid(key, where, "必须是对象")
    return value


def _only(key: str, obj: dict, where: str, allowed: set[str]) -> None:
    """不认识的项直接拒掉：拼错的键名要是悄悄存进去、读的时候又被忽略，管理员会以为改生效了。"""
    if unknown := sorted(set(obj) - allowed):
        raise _invalid(key, where, "有不认识的项：" + "、".join(str(name) for name in unknown))


def _text(key: str, obj: dict, field: str, max_length: int, *, required: bool = True) -> str | None:
    value = obj.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise _invalid(key, field, "不能为空")
        return None
    if not isinstance(value, str):
        raise _invalid(key, field, "必须是文字")
    value = value.strip()
    if len(value) > max_length:
        raise _invalid(key, field, f"不能超过 {max_length} 个字符")
    return value


def _integer(key: str, obj: dict, field: str, minimum: int, maximum: int) -> int:
    value = obj.get(field)
    if isinstance(value, bool) or not isinstance(value, int):
        raise _invalid(key, field, "必须是整数")
    if not minimum <= value <= maximum:
        raise _invalid(key, field, f"要在 {minimum} 到 {maximum} 之间")
    return value


def _choice(key: str, obj: dict, field: str, options: tuple) -> str:
    value = obj.get(field)
    if value not in options:
        raise _invalid(key, field, "只能是：" + "、".join(options))
    return value


def _company_info(key: str, value: dict) -> dict:
    _only(key, value, "", {"name", "tax_no", "legacy_tax_nos"})
    name = _text(key, value, "name", 128)
    tax_no = (_text(key, value, "tax_no", 20) or "").upper()
    if not tax_no.isalnum():
        raise _invalid(key, "tax_no", "只能是数字和字母")
    if len(tax_no) == 18 and not uscc_valid(tax_no):
        raise _invalid(key, "tax_no", "校验位不对，请核对税号")
    old = value.get("legacy_tax_nos", [])
    if not isinstance(old, list):
        raise _invalid(key, "legacy_tax_nos", "必须是数组")
    numbers = []
    for index, item in enumerate(old):
        where = f"legacy_tax_nos[{index}]"
        number = item.strip().upper() if isinstance(item, str) else ""
        if not number or len(number) > 20 or not number.isalnum():
            raise _invalid(key, where, "必须是税号（数字和字母，不超过 20 位）")
        if len(number) == 18 and not uscc_valid(number):
            raise _invalid(key, where, "校验位不对，请核对税号")
        numbers.append(number)
    return {"name": name, "tax_no": tax_no, "legacy_tax_nos": numbers}


def _category_map(key: str, value: dict) -> dict:
    _only(key, value, "", {"by_tax_category", "by_keyword"})
    by_tax, by_keyword = value.get("by_tax_category", []), value.get("by_keyword", [])
    if not isinstance(by_tax, list) or not isinstance(by_keyword, list):
        raise _invalid(key, "", "by_tax_category 和 by_keyword 必须是数组")
    taxes = []
    for index, rule in enumerate(by_tax):
        where = f"by_tax_category[{index}]"
        rule = _object(key, rule, where)
        _only(key, rule, where, {"tax_category", "name_contains", "category"})
        item = {
            "tax_category": _text(key, rule, "tax_category", 64),
            "category": _choice(key, rule, "category", CATEGORIES),
        }
        if contains := _text(key, rule, "name_contains", 64, required=False):
            item["name_contains"] = contains
        taxes.append(item)
    keywords = []
    for index, rule in enumerate(by_keyword):
        where = f"by_keyword[{index}]"
        rule = _object(key, rule, where)
        _only(key, rule, where, {"keyword", "category"})
        keywords.append(
            {"keyword": _text(key, rule, "keyword", 64), "category": _choice(key, rule, "category", CATEGORIES)}
        )
    return {"by_tax_category": taxes, "by_keyword": keywords}


def _meal_rate(key: str, value: dict) -> dict:
    _only(key, value, "", {"cents"})
    return {"cents": _integer(key, value, "cents", 0, 1_000_000)}  # 最多一万元一天


def _meal_strategy(key: str, value: dict) -> dict:
    _only(key, value, "", {"strategy"})
    return {"strategy": _choice(key, value, "strategy", ("A", "B"))}


def _travel(key: str, value: dict) -> dict:
    _only(key, value, "", {"default_cents"})
    return {"default_cents": _integer(key, value, "default_cents", 0, 1_000_000)}


def _lock_days(key: str, value: dict) -> dict:
    _only(key, value, "", {"days"})
    return {"days": _integer(key, value, "days", 1, 365)}


def _confidence(key: str, value: dict) -> dict:
    _only(key, value, "", {"percent"})
    return {"percent": _integer(key, value, "percent", 0, 100)}


def _other_policy(key: str, value: dict) -> dict:
    _only(key, value, "", {"action"})
    # hold：暂停使用，等财务放行；allow：不拦截，照常可用
    return {"action": _choice(key, value, "action", ("hold", "allow"))}


_VALIDATORS = {
    "company.info": _company_info,
    "category.map": _category_map,
    "meal.default_rate": _meal_rate,
    "meal.default_strategy": _meal_strategy,
    "allowance.travel": _travel,
    "draft.lock_days": _lock_days,
    "ai.confidence_threshold": _confidence,
    "buyer.other_policy": _other_policy,
}
