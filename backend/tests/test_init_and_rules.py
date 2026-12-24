"""初始化命令和规则读写。"""

import argparse
import json
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import func, select

from app import cli
from app.core.errors import AppError
from app.core.security import verify_password
from app.models import SettingRule, User
from app.schemas.invoice import InvoiceFields
from app.services import rules
from app.services.invoice_checks import judge_buyer
from tests.conftest import make_user
from tests.factories import BUYER, BUYER_ID, SELLER_ID


def test_alembic_config_finds_migrations(engine):
    # 命令行工具不依赖当前目录也能找到迁移脚本并执行
    cfg = cli.alembic_config()
    assert (Path(cfg.get_main_option("script_location")) / "env.py").is_file()
    with engine.begin() as connection:
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "head")


def test_export_openapi_gives_the_frontend_typed_endpoints(capsys):
    """前端从接口定义生成类型。列表要带着每一行的字段，不能是一个泛泛的对象。"""
    cli.cmd_export_openapi(None)
    spec = json.loads(capsys.readouterr().out)

    summary = spec["paths"]["/api/v1/invoices/summary"]["get"]["responses"]["200"]["content"]["application/json"][
        "schema"
    ]
    assert summary["$ref"] == "#/components/schemas/InvoiceStatusCounts"
    listing = spec["paths"]["/api/v1/invoices"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert listing["$ref"] == "#/components/schemas/PageResult_InvoiceSummary_"
    assert spec["components"]["schemas"]["InvoiceSummary"]["properties"]["user_name"]["anyOf"][0]["type"] == "string"
    users = spec["paths"]["/api/v1/admin/users"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert users["$ref"] == "#/components/schemas/PageResult_UserWithStats_"


def test_init_creates_admin_and_rules_once(db):
    created, added = cli.init_db(db, admin_password="adminpass1", admin_name=None, department=None)
    assert (created, added) == (True, len(rules.DEFAULT_RULES))
    admin = db.scalar(select(User).where(User.username == "admin"))
    assert admin.role == "admin"
    assert admin.must_change_password is True  # 初始密码来自配置，首次登录必须改
    assert verify_password("adminpass1", admin.password_hash)

    again = cli.init_db(db, admin_password="anotherpass1", admin_name=None, department=None)  # 重复执行不改密码
    assert again == (False, 0)
    assert db.scalar(select(func.count()).select_from(User)) == 1
    assert db.scalar(select(func.count()).select_from(SettingRule)) == len(rules.DEFAULT_RULES)
    assert verify_password("adminpass1", admin.password_hash)
    assert not verify_password("anotherpass1", admin.password_hash)


def test_add_user_lowercases_and_rejects_duplicates(db):
    cli.init_db(db, admin_password="adminpass1", admin_name=None, department=None)
    user = cli.add_user(db, username=" Zhang ", name="张三", role="finance", password="password123")
    assert user.username == "zhang"
    assert user.must_change_password is True
    with pytest.raises(ValueError, match="已存在"):
        cli.add_user(db, username="zhang", name="张三", role="employee", password="password123")


WRONG_DIGIT = BUYER_ID[:-1] + ("0" if BUYER_ID[-1] != "0" else "1")  # 同一个税号，校验位故意写错


def test_company_info_is_cleaned_up_and_takes_effect(db):
    """公司抬头填好后，公司开的票判为“公司”，别家公司的票判为“其他”；不合法的值被拦住，已有值不动。"""
    admin = make_user(db, "admin", role="admin")
    rules.set_rule(
        db,
        "company.info",
        {"name": " 测试甲有限公司 ", "tax_no": BUYER_ID.lower(), "legacy_tax_nos": [" 330100123456789 "]},
        actor_id=admin.id,
    )
    company = rules.get_rule(db, "company.info")
    assert company == {"name": "测试甲有限公司", "tax_no": BUYER_ID, "legacy_tax_nos": ["330100123456789"]}

    def title(name, tax_no):
        return judge_buyer(InvoiceFields(buyer_name=name, buyer_tax_no=tax_no), "张三", company)

    assert title(BUYER, BUYER_ID) == "company"
    assert title("", "330100123456789") == "company"  # 旧税号也认
    assert title("别家公司", SELLER_ID) == "other"
    assert title("张三", "") == "self"

    for bad in (
        {"name": "测试甲有限公司", "tax_no": WRONG_DIGIT},  # 校验位不对
        {"name": "测试甲有限公司"},  # 没填税号
        {"name": "  ", "tax_no": BUYER_ID},  # 名称是空的
        {"name": "测试甲有限公司", "tax_no": "9111-2222-3333"},  # 税号里有符号
        {"name": "测试甲有限公司", "tax_no": BUYER_ID, "legacy_tax_nos": "330100123456789"},  # 旧税号得是数组
        {"name": "测试甲有限公司", "tax_no": BUYER_ID, "legacy_tax_nos": [""]},
        {"name": "测试甲有限公司", "tax_no": BUYER_ID, "nickname": "甲公司"},  # 不认识的项
    ):
        with pytest.raises(AppError) as caught:
            rules.set_rule(db, "company.info", bad, actor_id=admin.id)
        assert (caught.value.status, caught.value.code) == (400, "VALIDATION_FAILED"), bad
        assert caught.value.detail["key"] == "company.info"
    assert rules.get_rule(db, "company.info") == company  # 没填成的调用不改已有的值


@pytest.mark.parametrize(
    ("key", "value", "reason"),
    [
        ("meal.default_rate", {"cents": -1}, "要在 0 到"),
        ("meal.default_rate", {"cents": "6000"}, "必须是整数"),
        ("meal.default_rate", {"cents": 6000, "unit": "元"}, "不认识的项"),
        ("meal.default_rate", 6000, "必须是对象"),
        ("meal.default_strategy", {"strategy": "C"}, "只能是"),
        ("draft.lock_days", {"days": 0}, "要在 1 到"),
        ("draft.lock_days", {"days": True}, "必须是整数"),
        ("ai.confidence_threshold", {"percent": 101}, "要在 0 到 100"),
        ("buyer.other_policy", {"action": "whatever"}, "只能是"),
        ("allowance.travel", {"default_cents": 10000.5}, "必须是整数"),
        ("category.map", {"by_tax_category": [{"tax_category": "运输服务", "category": "火车"}]}, "只能是"),
        ("category.map", {"by_keyword": [{"category": "住宿"}]}, "不能为空"),
        ("category.map", {"by_keyword": "住宿"}, "必须是数组"),
        ("category.map", {"by_tax_category": ["运输服务"]}, "by_tax_category[0]：必须是对象"),
    ],
)
def test_bad_rule_values_are_rejected_with_a_reason(db, key, value, reason):
    admin = make_user(db, "admin", role="admin")
    with pytest.raises(AppError) as caught:
        rules.set_rule(db, key, value, actor_id=admin.id)
    assert (caught.value.status, caught.value.code) == (400, "VALIDATION_FAILED")
    assert reason in caught.value.detail["error"]
    assert db.scalar(select(func.count()).select_from(SettingRule)) == 0  # 不合法的值不入库


def test_every_default_rule_passes_its_own_validation():
    """每条默认规则都能原样保存一遍，不然页面上打开规则、没改就点保存会报错。公司抬头除外：默认值就是“还没填”。"""
    for key, (value, _) in rules.DEFAULT_RULES.items():
        if key != "company.info":
            assert rules.validate_rule(key, value) == value, key


def test_category_map_drops_blank_limits():
    """name_contains 留空的规则不带这个键：读规则的地方按“没有这个键就是不限定”来写。"""
    value = rules.validate_rule(
        "category.map",
        {
            "by_tax_category": [{"tax_category": " 运输服务 ", "name_contains": "  ", "category": "交通"}],
            "by_keyword": [{"keyword": "通行费 ", "category": "交通"}],
        },
    )
    assert value == {
        "by_tax_category": [{"tax_category": "运输服务", "category": "交通"}],
        "by_keyword": [{"keyword": "通行费", "category": "交通"}],
    }


def test_rules_get_and_set(db):
    admin = make_user(db, "admin", role="admin")

    assert rules.get_rule(db, "meal.default_rate") == {"cents": 6000}  # 没配置过时给默认值
    rules.set_rule(db, "meal.default_rate", {"cents": 8000}, actor_id=admin.id)
    assert rules.get_rule(db, "meal.default_rate") == {"cents": 8000}

    category_map = rules.get_rule(db, "category.map")
    category_map["by_keyword"].clear()
    assert rules.get_rule(db, "category.map")["by_keyword"]  # 改拿到的字典不会影响库里的值

    with pytest.raises(AppError) as unknown:
        rules.set_rule(db, "no.such_rule", {}, actor_id=admin.id)
    assert unknown.value.status == 404
    with pytest.raises(AppError):
        rules.get_rule(db, "no.such_rule")


def test_password_source_order():
    # 命令行参数优先于配置里的兜底值，有兜底值时不用交互输入
    args = argparse.Namespace(admin_password=None)
    assert cli._read_password(args, "admin_password", "fallback-pass1") == "fallback-pass1"
    args.admin_password = "from-argument"
    assert cli._read_password(args, "admin_password", "fallback-pass1") == "from-argument"


def test_seed_only_adds_missing_rules(db):
    admin = make_user(db, "admin", role="admin")
    rules.set_rule(db, "meal.default_rate", {"cents": 1234}, actor_id=admin.id)
    assert rules.seed(db, admin.id) == len(rules.DEFAULT_RULES) - 1
    assert rules.get_rule(db, "meal.default_rate") == {"cents": 1234}  # 改过的规则不被覆盖
    assert rules.seed(db, admin.id) == 0
