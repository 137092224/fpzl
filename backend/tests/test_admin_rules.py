"""规则配置接口：财务和管理员能看能改，员工不行；改完马上对新导入的票生效。票据都是合成的假票。"""

import io

from sqlalchemy import select
from starlette.datastructures import UploadFile

from app.models import AuditLog, ImportItem, Invoice
from app.services import rules
from app.services.uploads import ingest
from tests.conftest import bearer, login, make_user, run_worker
from tests.factories import BUYER, BUYER_ID, SELLER_ID, esh_pdf

BASE = "/api/v1/admin/rules"
OTHER_NUMBER = "26987654321012345678"
THIRD_NUMBER = "26111111111111111111"
WRONG_DIGIT = BUYER_ID[:-1] + ("0" if BUYER_ID[-1] != "0" else "1")  # 同一个税号，校验位故意写错


def import_one(db, storage, user, files: list[tuple[str, bytes]]) -> Invoice:
    """导入几个文件并处理完，返回入池的那张票（调用方保证只有一个文件入池）。"""
    uploads = [UploadFile(file=io.BytesIO(data), filename=name) for name, data in files]
    task = ingest(db, user, storage, uploads)
    run_worker(db, storage)
    [item] = db.scalars(
        select(ImportItem).where(ImportItem.invoice_id.is_not(None), ImportItem.task_id == task.id)
    ).all()
    return db.get(Invoice, item.invoice_id)


def test_only_finance_and_admin_can_see_and_change_rules(client, db):
    make_user(db, "emp")
    make_user(db, "fin", role="finance")
    employee = bearer(login(client, "emp", "password123"))
    finance = bearer(login(client, "fin", "password123"))

    assert client.get(BASE).status_code == 401
    assert client.get(BASE, headers=employee).status_code == 403
    assert client.put(f"{BASE}/draft.lock_days", headers=employee, json={"days": 7}).status_code == 403

    assert client.get(BASE, headers=finance).status_code == 200
    assert client.put(f"{BASE}/draft.lock_days", headers=finance, json={"days": 7}).status_code == 200
    make_user(db, "boss", role="admin")
    admin = bearer(login(client, "boss", "password123"))
    assert client.put(f"{BASE}/draft.lock_days", headers=admin, json={"days": 14}).status_code == 200


def test_list_gives_every_rule_including_untouched_defaults(client, db):
    make_user(db, "fin", role="finance")
    headers = bearer(login(client, "fin", "password123"))
    listed = client.get(BASE, headers=headers).json()["items"]
    assert [rule["key"] for rule in listed] == list(rules.DEFAULT_RULES)
    assert {rule["key"]: rule["value"] for rule in listed}["draft.lock_days"] == {"days": 30}
    assert all(rule["description"] and rule["updated_by"] is None for rule in listed)  # 没改过的：默认值，没有修改人

    client.put(f"{BASE}/draft.lock_days", headers=headers, json={"days": 7})
    after = {rule["key"]: rule for rule in client.get(BASE, headers=headers).json()["items"]}
    changed = after["draft.lock_days"]
    assert (changed["value"], changed["updated_by_name"], changed["updated_at"] is not None) == (
        {"days": 7},
        "fin",
        True,
    )
    assert after["meal.default_rate"]["updated_by"] is None  # 没改过的规则不受影响


def test_company_info_is_set_here_and_the_title_check_starts_working(client, db, storage):
    """公司抬头在后台设置里填。填之前分不出公司和其他抬头；填好以后公司开的票正常入池，别家公司抬头的票暂停使用。"""
    zhang = make_user(db, "zhang", name="张三")
    make_user(db, "fin", role="finance")
    finance = bearer(login(client, "fin", "password123"))
    rules.seed(db, zhang.id)

    before = import_one(
        db, storage, zhang, [("a.pdf", esh_pdf(number=OTHER_NUMBER, buyer="别家公司", buyer_id=SELLER_ID))]
    )
    assert (before.status, before.buyer_kind) == ("available", "unknown")

    saved = client.put(f"{BASE}/company.info", headers=finance, json={"name": BUYER, "tax_no": BUYER_ID.lower()})
    assert saved.status_code == 200, saved.text
    assert saved.json()["value"] == {"name": BUYER, "tax_no": BUYER_ID, "legacy_tax_nos": []}
    assert (saved.json()["updated_by_name"], saved.json()["description"]) == (
        "fin",
        rules.DEFAULT_RULES["company.info"][1],
    )

    ours = import_one(db, storage, zhang, [("ours.pdf", esh_pdf())])
    theirs = import_one(
        db, storage, zhang, [("theirs.pdf", esh_pdf(number=THIRD_NUMBER, buyer="别家公司", buyer_id=SELLER_ID))]
    )
    assert (ours.status, ours.buyer_kind) == ("available", "company")
    assert (theirs.status, theirs.buyer_kind) == ("held", "other")

    logged = db.scalars(select(AuditLog).where(AuditLog.action == "rule.update")).one()
    assert logged.detail["key"] == "company.info"
    assert logged.detail["before"] == {"name": "", "tax_no": "", "legacy_tax_nos": []}  # 改之前是默认的空值
    assert logged.detail["after"]["tax_no"] == BUYER_ID


def test_rejected_change_leaves_the_rule_as_it_was(client, db):
    make_user(db, "fin", role="finance")
    headers = bearer(login(client, "fin", "password123"))

    bad = client.put(f"{BASE}/company.info", headers=headers, json={"name": "测试甲有限公司", "tax_no": WRONG_DIGIT})
    assert bad.status_code == 400
    assert (bad.json()["code"], bad.json()["detail"]) == (
        "VALIDATION_FAILED",
        {"key": "company.info", "error": "tax_no：校验位不对，请核对税号"},
    )
    assert rules.get_rule(db, "company.info")["tax_no"] == ""  # 没改成，还是空的

    not_object = client.put(f"{BASE}/meal.default_rate", headers=headers, json=[6000])
    assert (not_object.status_code, not_object.json()["code"]) == (400, "VALIDATION_FAILED")
    unknown = client.put(f"{BASE}/no.such_rule", headers=headers, json={})
    assert (unknown.status_code, unknown.json()["code"]) == (404, "NOT_FOUND")
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "rule.update")) is None  # 没改成就不记


def test_changed_category_map_applies_to_new_imports(client, db, storage):
    """验收清单第 6 片的第一条：改分类映射后，新导入的票按新规则分类。"""
    zhang = make_user(db, "zhang")
    make_user(db, "fin", role="finance")
    headers = bearer(login(client, "fin", "password123"))
    rules.seed(db, zhang.id)
    first = import_one(db, storage, zhang, [("1.pdf", esh_pdf())])
    assert (first.category, first.category_source) == ("交通", "tax_class")  # 默认规则：运输服务 → 交通

    category_map = rules.get_rule(db, "category.map")
    for rule in category_map["by_tax_category"]:
        if rule["tax_category"] == "运输服务":
            rule["category"] = "住宿"
    assert client.put(f"{BASE}/category.map", headers=headers, json=category_map).status_code == 200

    second = import_one(db, storage, zhang, [("2.pdf", esh_pdf(number=OTHER_NUMBER))])
    assert (second.category, second.category_source) == ("住宿", "tax_class")


def test_rule_defaults_readable_by_every_logged_in_user_and_live(client, db):
    """口径 C3：GET /api/v1/rules/defaults 全员登录可读，只返回非敏感默认值；
    财务改完规则后，普通员工再读立即看到新值。"""
    make_user(db, "emp")
    make_user(db, "fin", role="finance")
    employee = bearer(login(client, "emp", "password123"))
    finance = bearer(login(client, "fin", "password123"))

    assert client.get("/api/v1/rules/defaults").status_code == 401
    defaults = client.get("/api/v1/rules/defaults", headers=employee)
    assert defaults.status_code == 200
    assert defaults.json() == {"meal_rate_cents": 6000, "meal_strategy": "A", "travel_rate_cents": 10000}

    assert client.put(f"{BASE}/meal.default_rate", headers=finance, json={"cents": 8000}).status_code == 200
    assert client.put(f"{BASE}/meal.default_strategy", headers=finance, json={"strategy": "B"}).status_code == 200
    assert client.put(f"{BASE}/allowance.travel", headers=finance, json={"default_cents": 12000}).status_code == 200

    changed = client.get("/api/v1/rules/defaults", headers=employee)
    assert changed.status_code == 200
    assert changed.json() == {"meal_rate_cents": 8000, "meal_strategy": "B", "travel_rate_cents": 12000}
