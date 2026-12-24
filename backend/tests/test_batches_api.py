"""批次接口：A 模式锁票、补贴、B2 配票、格子操作、状态流转和权限。

发票直接往数据库里插（不走导入流水线），指纹保证唯一。
"""

import itertools
from datetime import UTC, date, datetime

from sqlalchemy import select

from app.models import AuditLog, Batch, Invoice
from tests.conftest import bearer, login, make_user

BASE = "/api/v1/batches"
PASSWORD = "password123"
_counter = itertools.count(1)


def headers_of(client, username: str) -> dict:
    return bearer(login(client, username, PASSWORD))


def make_invoice(
    db,
    user,
    category: str = "交通",
    total: int = 10000,
    issue: date = date(2026, 9, 14),
    seller: str = "测试乙有限公司",
    status: str = "available",
) -> Invoice:
    number = f"26{next(_counter):018d}"
    invoice = Invoice(
        user_id=user.id,
        status=status,
        parse_method="direct",
        layout_type="esh_pdf",
        invoice_type="数电票普票",
        invoice_number=number,
        fingerprint=f"ELEC:{number}",
        seller_name=seller,
        buyer_name="测试甲有限公司",
        buyer_kind="company",
        issue_date=issue,
        amount_cents=total,
        tax_cents=0,
        total_cents=total,
        category=category,
        category_source="manual",
        extra={},
    )
    db.add(invoice)
    db.commit()
    return invoice


def create_a(client, headers, invoice_ids, **extra):
    body = {"source_mode": "A", "title": "差旅报销", "voucher_type": "simaa", "invoice_ids": invoice_ids}
    body.update(extra)
    return client.post(BASE, headers=headers, json=body)


def audit_actions(db, batch_id: int) -> list[str]:
    return list(
        db.scalars(
            select(AuditLog.action)
            .where(AuditLog.entity_type == "batch", AuditLog.entity_id == batch_id)
            .order_by(AuditLog.id)
        )
    )


def test_create_a_locks_invoices_and_totals(client, db):
    zhang = make_user(db, "zhang", name="张三")
    headers = headers_of(client, "zhang")
    transport = make_invoice(db, zhang, "交通", 21100)
    meal = make_invoice(db, zhang, "餐饮", 15000)
    resp = create_a(
        client,
        headers,
        [transport.id, meal.id],
        voucher_type="kingdee",
        allowances=[
            {
                "kind": "travel",
                "start_date": "2026-09-14",
                "end_date": "2026-09-15",
                "place": "杭州",
                "days": 2,
                "rate_cents": 10000,
            }
        ],
        trip={"start_date": "2026-09-14", "end_date": "2026-09-15", "route": "成都—杭州", "purpose": "方案评审"},
        loan_cents=50000,
    )
    assert resp.status_code == 201, resp.text
    batch = resp.json()
    assert batch["batch_no"].startswith("BX-") and batch["batch_no"].endswith("-0001")
    assert batch["status"] == "draft"
    assert batch["invoice_total_cents"] == 36100
    assert batch["allowance_total_cents"] == 20000  # 2 天 × 100 元
    assert batch["grand_total_cents"] == 56100
    assert batch["trip_days"] == 2
    assert batch["category_totals"] == {"餐饮": 15000, "住宿": 0, "加油": 0, "交通": 21100, "其他": 20000}
    assert batch["failed_invoice_ids"] == []
    assert {item["invoice_id"] for item in batch["invoices"]} == {transport.id, meal.id}
    db.expire_all()
    for invoice in (transport, meal):
        locked = db.get(Invoice, invoice.id)
        assert locked.status == "draft_locked"
        assert locked.locked_by_batch_id == batch["id"]
        assert locked.lock_expires_at is not None
    # 发票池列表里能看到所属批次号
    rows = client.get("/api/v1/invoices", headers=headers).json()["items"]
    assert {row["locked_batch_no"] for row in rows} == {batch["batch_no"]}
    assert "batch.create" in audit_actions(db, batch["id"])


def test_create_a_partial_failure_lists_failed_and_still_creates(client, db):
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    first = make_invoice(db, zhang, "交通", 21100)
    second = make_invoice(db, zhang, "住宿", 14000)
    assert create_a(client, headers, [first.id]).status_code == 201
    # 同一张票再选：锁不上进失败清单，其余照常生成
    resp = create_a(client, headers, [first.id, second.id])
    assert resp.status_code == 201, resp.text
    assert resp.json()["failed_invoice_ids"] == [first.id]
    assert resp.json()["invoice_total_cents"] == 14000


def test_create_a_all_failed_without_allowance_is_409(client, db):
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    invoice = make_invoice(db, zhang)
    assert create_a(client, headers, [invoice.id]).status_code == 201
    resp = create_a(client, headers, [invoice.id])
    assert resp.status_code == 409
    assert resp.json()["code"] == "INVOICE_NOT_AVAILABLE"
    assert resp.json()["detail"]["invoice_ids"] == [invoice.id]
    # 没留下一个空草稿
    assert client.get(BASE, headers=headers).json()["total"] == 1


def test_create_a_empty_is_400_and_allowance_only_works(client, db):
    make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    assert create_a(client, headers, []).status_code == 400
    resp = create_a(
        client,
        headers,
        [],
        allowances=[
            {"kind": "meal", "start_date": "2026-09-14", "end_date": "2026-09-14", "days": 1, "rate_cents": 6000}
        ],
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["grand_total_cents"] == 6000
    assert resp.json()["category_totals"]["餐饮"] == 6000


def test_create_a_cannot_lock_someone_elses_invoice(client, db):
    zhang, li = make_user(db, "zhang"), make_user(db, "li")
    others = make_invoice(db, li)
    mine = make_invoice(db, zhang)
    resp = create_a(client, headers_of(client, "zhang"), [others.id, mine.id])
    assert resp.status_code == 201
    assert resp.json()["failed_invoice_ids"] == [others.id]


def test_list_visibility_and_filters(client, db):
    zhang, li = make_user(db, "zhang", name="张三"), make_user(db, "li", name="李四")
    zhang_invoice = make_invoice(db, zhang)
    li_invoice = make_invoice(db, li)
    create_a(client, headers_of(client, "zhang"), [zhang_invoice.id])
    create_a(client, headers_of(client, "li"), [li_invoice.id], voucher_type="kingdee")
    mine = client.get(BASE, headers=headers_of(client, "zhang")).json()
    assert mine["total"] == 1 and mine["items"][0]["user_name"] == "张三"
    make_user(db, "fin", role="finance")
    finance = headers_of(client, "fin")
    assert client.get(BASE, headers=finance).json()["total"] == 2
    assert client.get(BASE, headers=finance, params={"user_id": li.id}).json()["total"] == 1
    assert client.get(BASE, headers=finance, params={"voucher_type": "kingdee"}).json()["total"] == 1
    assert client.get(BASE, headers=finance, params={"status": "submitted"}).json()["total"] == 0
    assert client.get(BASE, headers=headers_of(client, "zhang"), params={"user_id": li.id}).status_code == 403


def test_detail_permission_and_patch_and_delete_releases(client, db):
    zhang, _li = make_user(db, "zhang"), make_user(db, "li")
    invoice = make_invoice(db, zhang)
    batch = create_a(client, headers_of(client, "zhang"), [invoice.id]).json()
    assert client.get(f"{BASE}/{batch['id']}", headers=headers_of(client, "li")).status_code == 403
    make_user(db, "fin", role="finance")
    assert client.get(f"{BASE}/{batch['id']}", headers=headers_of(client, "fin")).status_code == 200
    patched = client.patch(
        f"{BASE}/{batch['id']}",
        headers=headers_of(client, "zhang"),
        json={"title": "改过的标题", "loan_cents": 12300},
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "改过的标题" and patched.json()["loan_cents"] == 12300
    assert client.delete(f"{BASE}/{batch['id']}", headers=headers_of(client, "zhang")).status_code == 204
    db.expire_all()
    released = db.get(Invoice, invoice.id)
    assert released.status == "available" and released.locked_by_batch_id is None
    assert client.get(f"{BASE}/{batch['id']}", headers=headers_of(client, "zhang")).status_code == 404
    assert client.get(BASE, headers=headers_of(client, "zhang")).json()["total"] == 0
    assert "batch.delete" in audit_actions(db, batch["id"])


def test_add_and_remove_invoice_and_replace_allowances(client, db):
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    first = make_invoice(db, zhang, "交通", 10000)
    second = make_invoice(db, zhang, "住宿", 14000)
    batch = create_a(client, headers, [first.id]).json()
    added = client.post(f"{BASE}/{batch['id']}/invoices", headers=headers, json={"invoice_ids": [second.id, 999999]})
    assert added.status_code == 200
    assert added.json()["failed_invoice_ids"] == [999999]
    assert added.json()["grand_total_cents"] == 24000
    removed = client.delete(f"{BASE}/{batch['id']}/invoices/{first.id}", headers=headers)
    assert removed.json()["grand_total_cents"] == 14000
    db.expire_all()
    assert db.get(Invoice, first.id).status == "available"
    replaced = client.put(
        f"{BASE}/{batch['id']}/allowances",
        headers=headers,
        json={
            "allowances": [
                {
                    "kind": "lodging_saving",
                    "start_date": "2026-09-14",
                    "end_date": "2026-09-15",
                    "days": 2,
                    "rate_cents": 5000,
                }
            ]
        },
    )
    assert replaced.json()["allowance_total_cents"] == 10000
    assert replaced.json()["category_totals"]["其他"] == 10000
    actions = audit_actions(db, batch["id"])
    assert {"batch.invoice_add", "batch.invoice_remove", "batch.allowances_update"} <= set(actions)


def test_submit_withdraw_return_archive_unarchive(client, db):
    zhang = make_user(db, "zhang")
    make_user(db, "fin", role="finance")
    headers, finance = headers_of(client, "zhang"), headers_of(client, "fin")
    invoice = make_invoice(db, zhang)
    batch = create_a(client, headers, [invoice.id]).json()
    url = f"{BASE}/{batch['id']}"
    assert client.post(f"{url}/archive", headers=finance).status_code == 409  # 草稿不能归档
    submitted = client.post(f"{url}/submit", headers=headers)
    assert submitted.json()["status"] == "submitted" and submitted.json()["submitted_at"]
    assert client.post(f"{url}/submit", headers=headers).status_code == 200  # 幂等
    db.expire_all()
    assert db.get(Invoice, invoice.id).status == "submitted_locked"
    assert client.delete(url, headers=headers).status_code == 409  # 非草稿不能删
    assert client.post(f"{url}/return", headers=finance, json={}).status_code == 400  # 退回必须填原因
    returned = client.post(f"{url}/return", headers=finance, json={"reason": "票据不全"})
    assert returned.json()["status"] == "draft" and returned.json()["return_reason"] == "票据不全"
    db.expire_all()
    locked = db.get(Invoice, invoice.id)
    assert locked.status == "draft_locked" and locked.lock_expires_at is not None
    client.post(f"{url}/submit", headers=headers)
    assert client.post(f"{url}/archive", headers=headers).status_code == 403  # 员工不能归档
    archived = client.post(f"{url}/archive", headers=finance)
    assert archived.json()["status"] == "archived" and archived.json()["archived_at"]
    assert client.post(f"{url}/archive", headers=finance).status_code == 200  # 幂等
    db.expire_all()
    assert db.get(Invoice, invoice.id).status == "reimbursed"
    unarchived = client.post(f"{url}/unarchive", headers=finance, json={"reason": "金额有误"})
    assert unarchived.json()["status"] == "submitted"
    withdrawn = client.post(f"{url}/withdraw", headers=headers)
    assert withdrawn.json()["status"] == "draft"
    actions = audit_actions(db, batch["id"])
    for action in ("batch.submit", "batch.return", "batch.archive", "batch.unarchive", "batch.withdraw"):
        assert action in actions


def create_b2(client, headers, rows, **extra):
    body = {"source_mode": "B2", "title": "B2差旅", "voucher_type": "kingdee", "rows": rows}
    body.update(extra)
    return client.post(BASE, headers=headers, json=body)


B2_ROWS = [
    {
        "row_no": 1,
        "expense_date": "2026-09-14",
        "project": "杭州方案评审",
        "meal_cents": 15000,
        "lodging_cents": 14000,
        "transport_cents": 21100,
    },
    {"row_no": 2, "expense_date": "2026-09-15", "project": "返程", "meal_cents": 6000, "transport_cents": 20100},
]


def test_create_b2_auto_matches_and_meal_allowance(client, db):
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    meal_ticket = make_invoice(db, zhang, "餐饮", 9000)
    lodging = make_invoice(db, zhang, "住宿", 14000)
    transport = make_invoice(db, zhang, "交通", 20100, issue=date(2026, 9, 15))
    resp = create_b2(
        client,
        headers,
        B2_ROWS,
        meal_rate_cents=6000,
        meal_strategy="B",
        trip={"start_date": "2026-09-14", "end_date": "2026-09-15", "route": "成都—杭州", "purpose": "评审"},
    )
    assert resp.status_code == 201, resp.text
    batch = resp.json()
    cells = {(cell["row_no"], cell["category"]): cell for cell in batch["cells"]}
    # 第一天餐饮 15000，策略 B：餐补 6000 + 超出 9000 配票
    assert cells[(1, "餐饮")]["allowance_cents"] == 6000
    assert cells[(1, "餐饮")]["invoice_ids"] == [meal_ticket.id]
    # 第二天餐饮等于标准，全记餐补
    assert cells[(2, "餐饮")]["allowance_cents"] == 6000
    assert cells[(1, "住宿")]["invoice_ids"] == [lodging.id]
    assert cells[(2, "交通")]["invoice_ids"] == [transport.id]
    assert cells[(1, "交通")]["missing_cents"] == 21100  # 没票，缺票
    assert batch["missing_cents"] == 21100
    assert batch["invoice_total_cents"] == 9000 + 14000 + 20100
    assert batch["allowance_total_cents"] == 12000
    assert batch["grand_total_cents"] == batch["invoice_total_cents"] + 12000
    db.expire_all()
    assert db.get(Invoice, meal_ticket.id).status == "draft_locked"


def test_b2_missing_blocks_submit_until_unvouchered(client, db):
    make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    batch = create_b2(client, headers, B2_ROWS, meal_rate_cents=6000, meal_strategy="A").json()
    url = f"{BASE}/{batch['id']}"
    refused = client.post(f"{url}/submit", headers=headers)
    assert refused.status_code == 409
    assert refused.json()["code"] == "MISSING_INVOICES"
    assert refused.json()["detail"]["missing_cents"] == batch["missing_cents"]
    assert refused.json()["detail"]["cell_ids"]
    for cell in batch["cells"]:
        if cell["missing_cents"] > 0:
            resp = client.post(f"{url}/cells/{cell['id']}/unvouchered", headers=headers, json={"unvouchered": True})
            assert resp.status_code == 200
    detail = client.get(url, headers=headers).json()
    assert detail["missing_cents"] == 0
    assert detail["unvouchered_total_cents"] > 0
    assert detail["grand_total_cents"] == (
        detail["invoice_total_cents"] + detail["allowance_total_cents"] + detail["unvouchered_total_cents"]
    )
    assert client.post(f"{url}/submit", headers=headers).status_code == 200
    # 撤回后把无票支出改回缺票
    client.post(f"{url}/withdraw", headers=headers)
    cell = next(item for item in detail["cells"] if item["unvouchered_cents"] > 0)
    back = client.post(f"{url}/cells/{cell['id']}/unvouchered", headers=headers, json={"unvouchered": False})
    assert back.json()["missing_cents"] == cell["unvouchered_cents"]


def test_b2_candidates_and_swap(client, db):
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    exact = make_invoice(db, zhang, "住宿", 14000)
    close = make_invoice(db, zhang, "住宿", 15000)
    far = make_invoice(db, zhang, "住宿", 30000)
    batch = create_b2(
        client,
        headers,
        [{"row_no": 1, "expense_date": "2026-09-14", "project": "住宿", "lodging_cents": 14000}],
    ).json()
    cell = batch["cells"][0]
    assert cell["invoice_ids"] == [exact.id]  # 自动配上了同额同日的
    candidates = client.get(f"{BASE}/{batch['id']}/cells/{cell['id']}/candidates", headers=headers).json()
    assert candidates["total"] == 3
    assert candidates["items"][0]["id"] == exact.id
    assert candidates["items"][0]["bound"] is True
    assert candidates["items"][0]["allocated_cents"] == 14000
    assert [item["id"] for item in candidates["items"][1:]] == [close.id, far.id]  # 金额接近的在前
    # 人工换成 15000 的票：分配 14000，换出的票释放
    swapped = client.post(
        f"{BASE}/{batch['id']}/cells/{cell['id']}/swap", headers=headers, json={"invoice_ids": [close.id]}
    )
    assert swapped.status_code == 200, swapped.text
    new_cell = swapped.json()["cells"][0]
    assert new_cell["match_method"] == "manual"
    assert new_cell["allocations"] == [{"invoice_id": close.id, "allocated_cents": 14000}]
    db.expire_all()
    assert db.get(Invoice, exact.id).status == "available"
    assert db.get(Invoice, close.id).status == "draft_locked"
    # 换入分类不对的票被拒
    meal = make_invoice(db, zhang, "餐饮", 14000)
    refused = client.post(
        f"{BASE}/{batch['id']}/cells/{cell['id']}/swap", headers=headers, json={"invoice_ids": [meal.id]}
    )
    assert refused.status_code == 400
    # 清空格子：全记缺票，票释放
    cleared = client.post(f"{BASE}/{batch['id']}/cells/{cell['id']}/swap", headers=headers, json={"invoice_ids": []})
    assert cleared.json()["cells"][0]["missing_cents"] == 14000
    db.expire_all()
    assert db.get(Invoice, close.id).status == "available"
    assert "batch.swap" in audit_actions(db, batch["id"])


def test_b2_rows_paste_and_replace_keeps_unvouchered(client, db):
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    make_invoice(db, zhang, "交通", 20100, issue=date(2026, 9, 15))
    batch = create_b2(client, headers, B2_ROWS, meal_rate_cents=6000, meal_strategy="B").json()
    url = f"{BASE}/{batch['id']}"
    missing_cell = next(cell for cell in batch["cells"] if cell["row_no"] == 1 and cell["category"] == "交通")
    client.post(f"{url}/cells/{missing_cell['id']}/unvouchered", headers=headers, json={"unvouchered": True})
    paste = (
        "日期\t项目\t餐饮\t住宿\t加油\t交通\t其他\n"
        "2026-09-14\t杭州方案评审\t150.00\t140\t\t211\t\n"
        "2026-09-15\t返程\t60\t\t\t201\t"
    )
    replaced = client.put(f"{url}/rows", headers=headers, json={"paste_text": paste})
    assert replaced.status_code == 200, replaced.text
    detail = replaced.json()
    assert [row["subtotal_cents"] for row in detail["rows"]] == [50100, 26100]
    transport_cell = next(cell for cell in detail["cells"] if cell["row_no"] == 1 and cell["category"] == "交通")
    # 无票支出标记按（行号，分类）保留了下来
    assert transport_cell["unvouchered_cents"] == 21100
    assert transport_cell["missing_cents"] == 0
    assert "batch.rows_update" in audit_actions(db, batch["id"])
    rematched = client.post(f"{url}/match", headers=headers)
    assert rematched.status_code == 200
    assert "batch.match" in audit_actions(db, batch["id"])


def test_b2_create_requires_rows_and_defaults_meal_rule(client, db):
    make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    assert create_b2(client, headers, []).status_code == 400
    batch = create_b2(client, headers, B2_ROWS).json()
    assert batch["meal_rate_cents"] == 6000  # 规则默认值
    assert batch["meal_strategy"] == "A"


def test_b2_swap_big_invoice_partial_allocation_blocks_submit(client, db):
    """P0-2/C4：大票部分分摊草稿可暂存，提交硬拦截；换回等额票后可提交。"""
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    exact = make_invoice(db, zhang, "住宿", 14000)
    big = make_invoice(db, zhang, "住宿", 30000)
    batch = create_b2(
        client, headers, [{"row_no": 1, "expense_date": "2026-09-14", "project": "住宿", "lodging_cents": 14000}]
    ).json()
    cell = batch["cells"][0]
    swapped = client.post(
        f"{BASE}/{batch['id']}/cells/{cell['id']}/swap", headers=headers, json={"invoice_ids": [big.id]}
    )
    assert swapped.status_code == 200, swapped.text  # 草稿暂存允许
    refused = client.post(f"{BASE}/{batch['id']}/submit", headers=headers)
    assert refused.status_code == 409
    assert refused.json()["code"] == "INVOICE_NOT_FULLY_ALLOCATED"
    assert refused.json()["detail"]["invoice_ids"] == [big.id]
    assert refused.json()["detail"]["unallocated"][0]["diff_cents"] == 16000
    # 换回等额票后提交通过，归档不产生作废金额
    client.post(f"{BASE}/{batch['id']}/cells/{cell['id']}/swap", headers=headers, json={"invoice_ids": [exact.id]})
    assert client.post(f"{BASE}/{batch['id']}/submit", headers=headers).status_code == 200


def test_zero_amount_batch_submit_is_409(client, db):
    """P0-2：A 模式移出全部发票、B2 全零明细，提交都拦截。"""
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    invoice = make_invoice(db, zhang)
    batch = create_a(client, headers, [invoice.id]).json()
    removed = client.delete(f"{BASE}/{batch['id']}/invoices/{invoice.id}", headers=headers)
    assert removed.status_code == 200, removed.text
    refused = client.post(f"{BASE}/{batch['id']}/submit", headers=headers)
    assert refused.status_code == 409
    assert refused.json()["code"] == "EMPTY_BATCH"

    zero = create_b2(client, headers, [{"row_no": 1, "expense_date": "2026-09-14", "project": "零元行"}]).json()
    refused = client.post(f"{BASE}/{zero['id']}/submit", headers=headers)
    assert refused.status_code == 409
    assert refused.json()["code"] == "EMPTY_BATCH"


def test_b2_all_cells_missing_submit_reports_missing_not_empty(client, db):
    """AI-0 补修：B2 全格缺票时总额为 0，提交应报 MISSING_INVOICES 而非 EMPTY_BATCH。"""
    make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    batch = create_b2(
        client,
        headers,
        [
            {
                "row_no": 1,
                "expense_date": "2026-09-14",
                "project": "出差",
                "lodging_cents": 14000,
                "transport_cents": 21100,
            }
        ],
    ).json()
    assert batch["grand_total_cents"] == 0  # 没配上任何票、也无补贴
    assert batch["missing_cents"] == 14000 + 21100
    refused = client.post(f"{BASE}/{batch['id']}/submit", headers=headers)
    assert refused.status_code == 409
    assert refused.json()["code"] == "MISSING_INVOICES"
    assert refused.json()["detail"]["missing_cents"] == 14000 + 21100


def test_withdraw_return_unarchive_are_idempotent(client, db):
    """P0-3：撤回/退回/撤销归档重复调用成功且只记一次审计。"""
    zhang = make_user(db, "zhang")
    make_user(db, "fin", role="finance")
    headers, finance = headers_of(client, "zhang"), headers_of(client, "fin")
    invoice = make_invoice(db, zhang)
    batch = create_a(client, headers, [invoice.id]).json()
    url = f"{BASE}/{batch['id']}"
    client.post(f"{url}/submit", headers=headers)
    assert client.post(f"{url}/withdraw", headers=headers).status_code == 200
    assert client.post(f"{url}/withdraw", headers=headers).status_code == 200  # 重复撤回幂等
    client.post(f"{url}/submit", headers=headers)
    assert client.post(f"{url}/return", headers=finance, json={"reason": "票据不全"}).status_code == 200
    assert client.post(f"{url}/return", headers=finance, json={"reason": "票据不全"}).status_code == 200
    client.post(f"{url}/submit", headers=headers)
    client.post(f"{url}/archive", headers=finance)
    assert client.post(f"{url}/unarchive", headers=finance, json={"reason": "金额有误"}).status_code == 200
    assert client.post(f"{url}/unarchive", headers=finance, json={"reason": "金额有误"}).status_code == 200
    actions = audit_actions(db, batch["id"])
    assert actions.count("batch.withdraw") == 1
    assert actions.count("batch.return") == 1
    assert actions.count("batch.unarchive") == 1
    db.expire_all()
    assert db.get(Invoice, invoice.id).status == "submitted_locked"


def test_list_batches_date_filter_uses_shanghai_midnight(client, db):
    """P2-2：UTC 9-14 16:30 = 北京时间 9-15 00:30，按北京日期切分。"""
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    invoice = make_invoice(db, zhang)
    batch = create_a(client, headers, [invoice.id]).json()
    row = db.get(Batch, batch["id"])
    row.created_at = datetime(2026, 9, 14, 16, 30, tzinfo=UTC)
    db.commit()
    included = client.get(BASE, headers=headers, params={"date_from": "2026-09-15"}).json()
    assert [item["id"] for item in included["items"]] == [batch["id"]]
    excluded = client.get(BASE, headers=headers, params={"date_to": "2026-09-14"}).json()
    assert excluded["items"] == []


def mark_red_flushed(db, invoice):
    """模拟发票被红冲：只打标记、状态不动（红冲可能发生在锁票之后）。"""
    invoice.red_flushed_at = datetime.now(UTC)
    db.commit()
    db.expire_all()
    return invoice


def test_red_flushed_invoice_cannot_be_locked_into_a_batch(client, db):
    """QA-D3：被红冲的票（状态仍是 available）锁不上，单独建单报 409，混着好票建单时只进失败清单。"""
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    red = mark_red_flushed(db, make_invoice(db, zhang))
    good = make_invoice(db, zhang, "住宿", 14000)

    refused = create_a(client, headers, [red.id])
    assert refused.status_code == 409
    assert refused.json()["code"] == "INVOICE_NOT_AVAILABLE"
    assert refused.json()["detail"]["invoice_ids"] == [red.id]
    assert client.get(BASE, headers=headers).json()["total"] == 0
    db.expire_all()
    assert db.get(Invoice, red.id).status == "available"

    resp = create_a(client, headers, [red.id, good.id])
    assert resp.status_code == 201, resp.text
    assert resp.json()["failed_invoice_ids"] == [red.id]
    assert resp.json()["invoice_total_cents"] == 14000
    db.expire_all()
    assert db.get(Invoice, good.id).status == "draft_locked"


def test_red_flushed_invoice_is_not_auto_matched_in_b2(client, db):
    """QA-D3：B2 自动配票不拉被红冲的票，哪怕金额分类都对得上。"""
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    red = mark_red_flushed(db, make_invoice(db, zhang, "住宿", 14000))
    good = make_invoice(db, zhang, "住宿", 14000)
    batch = create_b2(
        client,
        headers,
        [{"row_no": 1, "expense_date": "2026-09-14", "project": "住宿", "lodging_cents": 14000}],
    ).json()
    cell = batch["cells"][0]
    assert cell["invoice_ids"] == [good.id]
    assert cell["missing_cents"] == 0
    db.expire_all()
    assert db.get(Invoice, red.id).status == "available"
    assert db.get(Invoice, good.id).status == "draft_locked"


def test_red_flushed_invoice_does_not_appear_in_candidates(client, db):
    """QA-D3：被红冲的票不出现在换票候选里。"""
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    good = make_invoice(db, zhang, "住宿", 14000)
    close = make_invoice(db, zhang, "住宿", 15000)
    red = mark_red_flushed(db, make_invoice(db, zhang, "住宿", 14000))
    batch = create_b2(
        client,
        headers,
        [{"row_no": 1, "expense_date": "2026-09-14", "project": "住宿", "lodging_cents": 14000}],
    ).json()
    cell = batch["cells"][0]
    assert cell["invoice_ids"] == [good.id]
    candidates = client.get(f"{BASE}/{batch['id']}/cells/{cell['id']}/candidates", headers=headers).json()
    assert candidates["total"] == 2
    assert [item["id"] for item in candidates["items"]] == [good.id, close.id]
    assert red.id not in {item["id"] for item in candidates["items"]}


def test_red_flushed_invoice_cannot_be_swapped_in(client, db):
    """QA-D3：人工换票换入被红冲的票报 409。"""
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    good = make_invoice(db, zhang, "住宿", 14000)
    red = mark_red_flushed(db, make_invoice(db, zhang, "住宿", 14000))
    batch = create_b2(
        client,
        headers,
        [{"row_no": 1, "expense_date": "2026-09-14", "project": "住宿", "lodging_cents": 14000}],
    ).json()
    cell = batch["cells"][0]
    assert cell["invoice_ids"] == [good.id]
    refused = client.post(
        f"{BASE}/{batch['id']}/cells/{cell['id']}/swap", headers=headers, json={"invoice_ids": [red.id]}
    )
    assert refused.status_code == 409
    assert refused.json()["code"] == "INVOICE_NOT_AVAILABLE"
    assert refused.json()["detail"]["invoice_ids"] == [red.id]
    db.expire_all()
    assert db.get(Invoice, red.id).status == "available"


def test_submit_blocked_when_an_invoice_is_red_flushed_after_locking(client, db):
    """QA-D3：锁票之后才被红冲的发票，提交时报 409 RED_FLUSHED_INVOICE，批次仍是草稿。"""
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    invoice = make_invoice(db, zhang)
    batch = create_a(client, headers, [invoice.id]).json()
    mark_red_flushed(db, invoice)
    url = f"{BASE}/{batch['id']}"
    refused = client.post(f"{url}/submit", headers=headers)
    assert refused.status_code == 409
    assert refused.json()["code"] == "RED_FLUSHED_INVOICE"
    assert refused.json()["detail"]["invoice_ids"] == [invoice.id]
    assert client.get(url, headers=headers).json()["status"] == "draft"
    db.expire_all()
    assert db.get(Invoice, invoice.id).status == "draft_locked"


def test_archive_blocked_when_an_invoice_is_red_flushed_after_submit(client, db):
    """QA-D3：提交之后才被红冲的发票，归档时报 409 RED_FLUSHED_INVOICE，批次仍是已提交。"""
    zhang = make_user(db, "zhang")
    make_user(db, "fin", role="finance")
    headers, finance = headers_of(client, "zhang"), headers_of(client, "fin")
    invoice = make_invoice(db, zhang)
    batch = create_a(client, headers, [invoice.id]).json()
    url = f"{BASE}/{batch['id']}"
    assert client.post(f"{url}/submit", headers=headers).status_code == 200
    mark_red_flushed(db, invoice)
    refused = client.post(f"{url}/archive", headers=finance)
    assert refused.status_code == 409
    assert refused.json()["code"] == "RED_FLUSHED_INVOICE"
    assert refused.json()["detail"]["invoice_ids"] == [invoice.id]
    assert client.get(url, headers=headers).json()["status"] == "submitted"
    db.expire_all()
    assert db.get(Invoice, invoice.id).status == "submitted_locked"


def test_releasing_a_red_flushed_invoice_goes_to_held(client, db):
    """QA-D3：从草稿移出被红冲的票，回到 held 而不是 available；没被红冲的照常回 available。"""
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    red = make_invoice(db, zhang, "交通", 10000)
    good = make_invoice(db, zhang, "住宿", 14000)
    batch = create_a(client, headers, [red.id, good.id]).json()
    mark_red_flushed(db, red)
    url = f"{BASE}/{batch['id']}"
    assert client.delete(f"{url}/invoices/{red.id}", headers=headers).status_code == 200
    db.expire_all()
    released = db.get(Invoice, red.id)
    assert released.status == "held" and released.locked_by_batch_id is None
    assert client.delete(f"{url}/invoices/{good.id}", headers=headers).status_code == 200
    db.expire_all()
    assert db.get(Invoice, good.id).status == "available"
