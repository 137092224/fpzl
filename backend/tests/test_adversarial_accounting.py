"""AI-4 对抗测试：账务口径 C1 / C4 / C6 与票据入池边界。

覆盖 docs/10 第 2 节统一裁决口径与 docs/07 对应条目：
- C1 西玛/金蝶应退应补三态（含 1 分钱边界），走真实接口生成 PDF 后抽文本核对；
- C4 B2 大票换票部分分摊：草稿可暂存、submit/archive 硬拦截、跨格补齐后放行，
  且与 maintenance.consistency_check 三处口径一致；超额分摊不许发生；
- 空批次（EMPTY_BATCH）与全格缺票（MISSING_INVOICES）严格区分；
- 免税 *** PDF 导入自动入池，且 *** 按 0 税额不豁免价税勾稽；
- 非增值税火车票复核放宽项与不放宽项、防重指纹、跨用户防重不泄漏姓名；
- C6 AI 红字票拦截（多种负号形态）、被红冲票的锁定（放行/锁票/复核/提交）。

已知/潜在缺陷用 xfail(strict=True) 标记并注明缺陷编号，详情见缺陷单。
"""

import io
import itertools
import json
from datetime import UTC, date, datetime

import httpx
import pymupdf
import pytest
from PIL import Image
from sqlalchemy import func, select
from starlette.datastructures import UploadFile

from app.ai import client as ai_client
from app.ai import crypto
from app.core.config import get_settings
from app.models import AiModelConfig, AiUsageLog, Batch, ImportItem, Invoice
from app.services import maintenance, rules
from app.services.uploads import ingest
from tests.conftest import bearer, login, make_user, run_worker
from tests.factories import BUYER, BUYER_ID, NUMBER, SELLER, SELLER_ID, esh_pdf

PASSWORD = "password123"
MASTER = "test-master-key-0123456789"
_counter = itertools.count(1)


def headers_of(client, username: str) -> dict:
    return bearer(login(client, username, PASSWORD))


def make_invoice(db, user, *, category="交通", total=10000, status="available", **overrides) -> Invoice:
    number = f"26{next(_counter):018d}"
    invoice = Invoice(
        user_id=user.id,
        status=status,
        parse_method="direct",
        layout_type="esh_pdf",
        invoice_type="数电票普票",
        invoice_number=number,
        fingerprint=f"ELEC:{number}",
        seller_name=SELLER,
        seller_tax_no=SELLER_ID,
        buyer_name=BUYER,
        buyer_tax_no=BUYER_ID,
        buyer_kind="company",
        issue_date=date(2026, 9, 14),
        amount_cents=total,
        tax_cents=0,
        total_cents=total,
        category=category,
        category_source="manual",
        extra={},
    )
    for key, value in overrides.items():
        setattr(invoice, key, value)
    db.add(invoice)
    db.commit()
    return invoice


def create_batch(client, headers, body) -> dict:
    resp = client.post("/api/v1/batches", headers=headers, json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def import_one(db, storage, user, name: str, data: bytes) -> ImportItem:
    task = ingest(db, user, storage, [UploadFile(file=io.BytesIO(data), filename=name)])
    run_worker(db, storage)
    return db.scalars(select(ImportItem).where(ImportItem.task_id == task.id)).one()


def pdf_text_and_size_mm(data: bytes) -> tuple[str, float, float]:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        page = doc[0]
        return page.get_text(), page.rect.width * 25.4 / 72, page.rect.height * 25.4 / 72


# ---------------------------------------------------------------- C1 应退应补


def test_c1_voucher_refund_direction_both_types_at_one_cent_boundary(client, db):
    """报销合计固定 ¥100.00，只改原借款：西玛与金蝶必须同口径（C1）。

    借款少 1 分 → 应补 ¥0.01；借款多 1 分 → 应退 ¥0.01；相等 → 只打 ¥0.00。
    走真实输出接口并抽 PDF 文本，防止「函数对、接口组装 refund_cents 反了」。
    """
    user = make_user(db, "zhang", name="张三")
    headers = headers_of(client, "zhang")
    invoice = make_invoice(db, user, total=10000)
    batch = create_batch(
        client,
        headers,
        {
            "source_mode": "A",
            "title": "C1核对",
            "voucher_type": "simaa",
            "invoice_ids": [invoice.id],
            "loan_cents": 9999,
        },
    )
    url = f"/api/v1/batches/{batch['id']}"
    cases = [
        (9999, "应补 ¥0.01", "应退 ¥"),
        (10001, "应退 ¥0.01", "应补 ¥"),
        (10000, "¥0.00", None),
        (0, "应补 ¥100.00", "应退 ¥"),
        (20000, "应退 ¥100.00", "应补 ¥"),
    ]
    sizes = {"simaa": (210, 110), "kingdee": (240, 120)}
    for loan_cents, expected, forbidden in cases:
        patched = client.patch(url, headers=headers, json={"loan_cents": loan_cents})
        assert patched.status_code == 200 and patched.json()["grand_total_cents"] == 10000
        for voucher_type, (width_mm, height_mm) in sizes.items():
            resp = client.post(
                f"{url}/outputs/voucher", headers=headers, json={"voucher_type": voucher_type, "mode": "blank"}
            )
            assert resp.status_code == 200, resp.text
            text, width, height = pdf_text_and_size_mm(resp.content)
            assert expected in text, (voucher_type, loan_cents, text)
            if forbidden:
                assert forbidden not in text, (voucher_type, loan_cents, text)
            else:
                assert "应退 ¥" not in text and "应补 ¥" not in text, (voucher_type, text)
            assert abs(width - width_mm) < 0.6 and abs(height - height_mm) < 0.6, voucher_type


# ---------------------------------------------------------------- C4 B2 分摊


def test_b2_big_invoice_partial_allocation_blocked_until_split_across_cells(client, db):
    """大票 ¥300 换进 ¥140 的格子：草稿暂存可以，提交必须硬拦截（C4）。

    补齐路径不是换回等额票，而是把剩余 ¥160 分摊到第二个格子；
    第三个格子再想分同一张票必须分不到（容量已满，不许超额分摊）。
    全程与 consistency_check 对照：未补齐时它报不一致，补齐后报干净。
    """
    user = make_user(db, "zhang", name="张三")
    make_user(db, "fin", role="finance")
    headers, finance = headers_of(client, "zhang"), headers_of(client, "fin")
    batch = create_batch(
        client,
        headers,
        {
            "source_mode": "B2",
            "title": "大票分摊",
            "voucher_type": "kingdee",
            "rows": [
                {"row_no": 1, "expense_date": "2026-09-14", "project": "住宿一", "lodging_cents": 14000},
                {"row_no": 2, "expense_date": "2026-09-15", "project": "住宿二", "lodging_cents": 16000},
                {"row_no": 3, "expense_date": "2026-09-16", "project": "住宿三", "lodging_cents": 10000},
            ],
        },
    )
    url = f"/api/v1/batches/{batch['id']}"
    cells = {cell["row_no"]: cell for cell in batch["cells"]}
    assert batch["missing_cents"] == 40000  # 建批时池里没票，三格全缺

    big = make_invoice(db, user, category="住宿", total=30000)
    swapped = client.post(f"{url}/cells/{cells[1]['id']}/swap", headers=headers, json={"invoice_ids": [big.id]})
    assert swapped.status_code == 200, swapped.text  # 草稿允许部分分摊暂存
    cell1 = next(cell for cell in swapped.json()["cells"] if cell["row_no"] == 1)
    assert cell1["allocations"] == [{"invoice_id": big.id, "allocated_cents": 14000}]

    # 先把另两格标无票，排除缺票干扰，单独验证「未全额分摊」拦截
    for row_no in (2, 3):
        resp = client.post(
            f"{url}/cells/{cells[row_no]['id']}/unvouchered", headers=headers, json={"unvouchered": True}
        )
        assert resp.status_code == 200, resp.text
    refused = client.post(f"{url}/submit", headers=headers)
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "INVOICE_NOT_FULLY_ALLOCATED"
    assert refused.json()["detail"]["invoice_ids"] == [big.id]
    assert refused.json()["detail"]["unallocated"] == [
        {"invoice_id": big.id, "allocated_cents": 14000, "total_cents": 30000, "diff_cents": 16000}
    ]
    mismatches = maintenance.consistency_check(db)
    assert [(m["invoice_id"], m["allocated_cents"], m["total_cents"]) for m in mismatches] == [(big.id, 14000, 30000)]
    db.expire_all()
    assert db.get(Invoice, big.id).status == "draft_locked"  # 拦截后仍锁在草稿里，没被释放或作废

    # 补齐：第二格改回缺票，再把大票剩余 ¥160 分摊进去
    client.post(f"{url}/cells/{cells[2]['id']}/unvouchered", headers=headers, json={"unvouchered": False})
    swapped2 = client.post(f"{url}/cells/{cells[2]['id']}/swap", headers=headers, json={"invoice_ids": [big.id]})
    assert swapped2.status_code == 200, swapped2.text
    cell2 = next(cell for cell in swapped2.json()["cells"] if cell["row_no"] == 2)
    assert cell2["allocations"] == [{"invoice_id": big.id, "allocated_cents": 16000}]

    # 超额尝试：第三格再分同一张票，容量已满，分摊总额仍须等于票面
    client.post(f"{url}/cells/{cells[3]['id']}/unvouchered", headers=headers, json={"unvouchered": False})
    swapped3 = client.post(f"{url}/cells/{cells[3]['id']}/swap", headers=headers, json={"invoice_ids": [big.id]})
    assert swapped3.status_code == 200, swapped3.text
    detail = swapped3.json()
    allocated_total = sum(
        alloc["allocated_cents"]
        for cell in detail["cells"]
        for alloc in cell["allocations"]
        if alloc["invoice_id"] == big.id
    )
    assert allocated_total == 30000
    assert detail["missing_cents"] == 10000  # 第三格仍缺票，没被超额分摊填上
    refused = client.post(f"{url}/submit", headers=headers)
    assert refused.json()["code"] == "MISSING_INVOICES"
    assert maintenance.consistency_check(db) == []  # 分摊已全额，一致性检查干净

    # 第三格标无票后放行：提交 + 财务归档，大票转已报销，金额一分不丢
    client.post(f"{url}/cells/{cells[3]['id']}/unvouchered", headers=headers, json={"unvouchered": True})
    submitted = client.post(f"{url}/submit", headers=headers)
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert (body["invoice_total_cents"], body["unvouchered_total_cents"], body["grand_total_cents"]) == (
        30000,
        10000,
        40000,
    )
    assert client.post(f"{url}/archive", headers=finance).status_code == 200
    db.expire_all()
    assert db.get(Invoice, big.id).status == "reimbursed"


def test_archive_also_blocks_partially_allocated_batch(client, db):
    """archive 与 submit 共用 _check_submittable：即使批次以脏数据形态
    直接处于 submitted（绕过提交拦截的历史/导入数据），归档仍须拦截，
    不能把未分摊余额归档作废。"""
    user = make_user(db, "zhang")
    make_user(db, "fin", role="finance")
    headers, finance = headers_of(client, "zhang"), headers_of(client, "fin")
    batch = create_batch(
        client,
        headers,
        {
            "source_mode": "B2",
            "title": "脏数据归档",
            "voucher_type": "kingdee",
            "rows": [{"row_no": 1, "expense_date": "2026-09-14", "project": "住宿", "lodging_cents": 14000}],
        },
    )
    url = f"/api/v1/batches/{batch['id']}"
    big = make_invoice(db, user, category="住宿", total=30000)
    cell_id = batch["cells"][0]["id"]
    assert (
        client.post(f"{url}/cells/{cell_id}/swap", headers=headers, json={"invoice_ids": [big.id]}).status_code == 200
    )

    # 模拟绕过 submit 的脏状态：批次已提交、票已提交锁定，但只分摊了 140/300
    row = db.get(Batch, batch["id"])
    row.status = "submitted"
    invoice = db.get(Invoice, big.id)
    invoice.status = "submitted_locked"
    invoice.lock_expires_at = None
    db.commit()

    refused = client.post(f"{url}/archive", headers=finance)
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "INVOICE_NOT_FULLY_ALLOCATED"
    assert refused.json()["detail"]["unallocated"][0]["diff_cents"] == 16000
    db.expire_all()
    assert db.get(Batch, batch["id"]).status == "submitted"
    assert db.get(Invoice, big.id).status == "submitted_locked"  # 没被归档成 reimbursed


def test_empty_batch_vs_all_missing_cells_are_distinguished(client, db):
    """EMPTY_BATCH 只给真空批次；全格缺票（总额也是 0）必须报缺票，
    否则用户不知道该补票还是该删批次。补贴/无票支出撑起的批次不是空批次。"""
    # A 模式移出唯一发票 → 空批次
    user_a = make_user(db, "empa")
    heads_a = headers_of(client, "empa")
    invoice = make_invoice(db, user_a)
    batch = create_batch(
        client, heads_a, {"source_mode": "A", "title": "空批次", "voucher_type": "simaa", "invoice_ids": [invoice.id]}
    )
    url = f"/api/v1/batches/{batch['id']}"
    assert client.delete(f"{url}/invoices/{invoice.id}", headers=heads_a).status_code == 200
    refused = client.post(f"{url}/submit", headers=heads_a)
    assert (refused.status_code, refused.json()["code"]) == (409, "EMPTY_BATCH")

    # A 模式只有补贴 → 不是空批次，可提交
    allowance_only = create_batch(
        client,
        heads_a,
        {
            "source_mode": "A",
            "title": "纯补贴",
            "voucher_type": "simaa",
            "invoice_ids": [],
            "allowances": [
                {"kind": "meal", "start_date": "2026-09-14", "end_date": "2026-09-14", "days": 1, "rate_cents": 6000}
            ],
        },
    )
    submitted = client.post(f"/api/v1/batches/{allowance_only['id']}/submit", headers=heads_a)
    assert submitted.status_code == 200 and submitted.json()["grand_total_cents"] == 6000

    # B2 全零明细 → 空批次；B2 全格缺票 → 缺票（带金额与格子清单）
    make_user(db, "empb")
    heads_b = headers_of(client, "empb")
    zero = create_batch(
        client,
        heads_b,
        {
            "source_mode": "B2",
            "title": "全零行",
            "voucher_type": "kingdee",
            "rows": [{"row_no": 1, "expense_date": "2026-09-14", "project": "零元行"}],
        },
    )
    refused = client.post(f"/api/v1/batches/{zero['id']}/submit", headers=heads_b)
    assert (refused.status_code, refused.json()["code"]) == (409, "EMPTY_BATCH")

    missing = create_batch(
        client,
        heads_b,
        {
            "source_mode": "B2",
            "title": "全格缺票",
            "voucher_type": "kingdee",
            "rows": [
                {
                    "row_no": 1,
                    "expense_date": "2026-09-14",
                    "project": "出差",
                    "lodging_cents": 14000,
                    "transport_cents": 21100,
                }
            ],
        },
    )
    assert missing["grand_total_cents"] == 0 and missing["missing_cents"] == 35100
    refused = client.post(f"/api/v1/batches/{missing['id']}/submit", headers=heads_b)
    assert (refused.status_code, refused.json()["code"]) == (409, "MISSING_INVOICES")
    assert refused.json()["detail"]["missing_cents"] == 35100
    assert sorted(refused.json()["detail"]["cell_ids"]) == sorted(cell["id"] for cell in missing["cells"])

    # 全格缺票全部标无票支出后 → 可提交，总额等于无票支出，不是空批次
    for cell in missing["cells"]:
        resp = client.post(
            f"/api/v1/batches/{missing['id']}/cells/{cell['id']}/unvouchered",
            headers=heads_b,
            json={"unvouchered": True},
        )
        assert resp.status_code == 200, resp.text
    submitted = client.post(f"/api/v1/batches/{missing['id']}/submit", headers=heads_b)
    assert submitted.status_code == 200, submitted.text
    assert (submitted.json()["unvouchered_total_cents"], submitted.json()["grand_total_cents"]) == (35100, 35100)

    # 部分配上、部分缺票（总额 > 0）→ 仍报缺票，不许误报空批次
    user_c = make_user(db, "empc")
    heads_c = headers_of(client, "empc")
    make_invoice(db, user_c, category="住宿", total=14000)
    partial = create_batch(
        client,
        heads_c,
        {
            "source_mode": "B2",
            "title": "部分缺票",
            "voucher_type": "kingdee",
            "rows": [
                {
                    "row_no": 1,
                    "expense_date": "2026-09-14",
                    "project": "出差",
                    "lodging_cents": 14000,
                    "transport_cents": 21100,
                }
            ],
        },
    )
    assert partial["grand_total_cents"] == 14000 and partial["missing_cents"] == 21100
    refused = client.post(f"/api/v1/batches/{partial['id']}/submit", headers=heads_c)
    assert (refused.status_code, refused.json()["code"]) == (409, "MISSING_INVOICES")
    assert refused.json()["detail"]["missing_cents"] == 21100


# ---------------------------------------------------------------- 免税 *** PDF


def test_tax_exempt_star_pdf_imports_straight_to_available_pool(db, storage):
    """免税票税额栏印 ***：按 0 税额直读入池并自动可用，不进待复核；
    但 *** 不是勾稽豁免——价税合计对不上时仍须进待复核。"""
    user = make_user(db, "zhang", name="张三")
    rules.seed(db, user.id)
    rules.set_rule(db, "company.info", {"name": BUYER, "tax_no": BUYER_ID, "legacy_tax_nos": []}, actor_id=user.id)
    db.commit()

    data = esh_pdf(amount="26.51", tax="***", total="26.51", upper="贰拾陆圆伍角壹分", rate="免税")
    item = import_one(db, storage, user, "免税票.pdf", data)
    assert item.result == "ok", item.message
    invoice = db.get(Invoice, item.invoice_id)
    assert (invoice.status, invoice.buyer_kind, invoice.parse_method) == ("available", "company", "direct")
    assert (invoice.amount_cents, invoice.tax_cents, invoice.total_cents) == (2651, 0, 2651)
    assert invoice.fingerprint == f"ELEC:{NUMBER}"
    assert [(row.amount_cents, row.tax_cents, row.total_cents) for row in invoice.items] == [(2651, 0, 2651)]
    assert invoice.extra["review_problems"] == []
    db.refresh(user)
    assert user.storage_used_bytes == len(data)

    # 同样是 ***，但价税合计比金额多 0.80：进待复核，票面原值留 extra 对照
    bad = esh_pdf(
        number="26987654321012345678", amount="26.51", tax="***", total="27.31", upper="贰拾柒圆叁角壹分", rate="免税"
    )
    item = import_one(db, storage, user, "免税勾稽不平.pdf", bad)
    assert item.result == "review", item.message
    invoice = db.get(Invoice, item.invoice_id)
    assert invoice.status == "pending_review"
    assert (invoice.amount_cents, invoice.tax_cents, invoice.total_cents) == (2651, 0, 2651)
    assert invoice.extra["printed_total_cents"] == 2731
    assert any("价税合计" in problem for problem in invoice.extra["review_problems"])


# ---------------------------------------------------------------- 火车票


def pending_invoice(db, user) -> Invoice:
    return make_invoice(
        db,
        user,
        status="pending_review",
        parse_method="manual",
        layout_type="image",
        invoice_type=None,
        invoice_number=None,
        fingerprint=f"IMG:{next(_counter):064d}",
        seller_name=None,
        seller_tax_no=None,
        buyer_name=None,
        buyer_tax_no=None,
        buyer_kind="unknown",
        issue_date=None,
        amount_cents=None,
        tax_cents=None,
        total_cents=None,
        category=None,
        category_source=None,
    )


TRAIN_FIELDS = {
    "invoice_type": "火车票",
    "invoice_number": "E123456789",
    "seller_name": "中国铁路",
    "seller_tax_no": None,
    "buyer_name": None,
    "buyer_tax_no": None,
    "issue_date": "2026-02-11",
    "amount_cents": 2651,
    "tax_cents": 0,
    "total_cents": 2651,
    "total_in_words": "贰拾陆圆伍角壹分",
    "items": [{"name": "铁路客运服务费", "tax_category": None, "tax_rate": None, "amount_cents": 2651, "tax_cents": 0}],
}


def test_train_ticket_review_relaxations_do_not_waive_money_date_or_number(client, db):
    """火车票放宽的是税号/购方/票号位数；金额勾稽、日期、票号非空照常拦。
    防重指纹 NONVAT:类型:票号跨用户生效，且拒绝信息不泄漏先导入者姓名。"""
    user_a = make_user(db, "empa", name="员工甲")
    user_b = make_user(db, "empb", name="员工乙")
    heads_a, heads_b = headers_of(client, "empa"), headers_of(client, "empb")

    first = pending_invoice(db, user_a)
    reviewed = client.post(
        f"/api/v1/invoices/{first.id}/review", headers=heads_a, json={"fields": TRAIN_FIELDS, "category": "交通"}
    )
    assert reviewed.status_code == 200, reviewed.text
    assert (reviewed.json()["status"], reviewed.json()["category"]) == ("available", "交通")
    db.expire_all()
    assert db.get(Invoice, first.id).fingerprint == "NONVAT:火车票:E123456789"

    # B 复核同一张火车票：409 防重，仍待复核，指纹不被改写，响应不带 A 姓名
    second = pending_invoice(db, user_b)
    original_fingerprint = second.fingerprint
    clash = client.post(
        f"/api/v1/invoices/{second.id}/review", headers=heads_b, json={"fields": TRAIN_FIELDS, "category": "交通"}
    )
    assert (clash.status_code, clash.json()["code"]) == (409, "STATE_CONFLICT")
    assert "员工甲" not in clash.text
    db.expire_all()
    row = db.get(Invoice, second.id)
    assert row.status == "pending_review" and row.fingerprint == original_fingerprint

    # 同号但不同凭据类型（行程单）是另一张凭据，指纹不同、可以入池
    itinerary = pending_invoice(db, user_b)
    fields = {**TRAIN_FIELDS, "invoice_type": "行程单"}
    reviewed = client.post(
        f"/api/v1/invoices/{itinerary.id}/review", headers=heads_b, json={"fields": fields, "category": "交通"}
    )
    assert reviewed.status_code == 200, reviewed.text
    db.expire_all()
    assert db.get(Invoice, itinerary.id).fingerprint == "NONVAT:行程单:E123456789"

    # 不放宽项：无票号、价税不平、未来日期、明细不平，逐个仍须 400 且留在待复核
    invalid_cases = [
        ({**TRAIN_FIELDS, "invoice_number": "E999999999", "total_cents": 9999}, "价税合计"),
        ({**TRAIN_FIELDS, "invoice_number": None}, "票号"),
        ({**TRAIN_FIELDS, "invoice_number": "E888888888", "issue_date": "2999-01-01"}, "开票日期"),
        (
            {
                **TRAIN_FIELDS,
                "invoice_number": "E777777777",
                "items": [
                    {
                        "name": "铁路客运服务费",
                        "tax_category": None,
                        "tax_rate": None,
                        "amount_cents": 1000,
                        "tax_cents": 0,
                    }
                ],
            },
            "明细",
        ),
    ]
    for fields, keyword in invalid_cases:
        target = pending_invoice(db, user_a)
        refused = client.post(
            f"/api/v1/invoices/{target.id}/review", headers=heads_a, json={"fields": fields, "category": "交通"}
        )
        assert refused.status_code == 400, (keyword, refused.text)
        assert any(keyword in problem for problem in refused.json()["detail"]["problems"]), refused.text
        db.expire_all()
        assert db.get(Invoice, target.id).status == "pending_review", keyword


# ---------------------------------------------------------------- AI 通道夹具


@pytest.fixture
def ai_channel(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_master_key", MASTER)
    enc, nonce = crypto.encrypt_api_key("sk-test-1234", MASTER)
    channel = AiModelConfig(
        name="视觉通道",
        provider="example",
        model="vision-1",
        capability="vision",
        base_url="https://example.invalid/v1",
        api_key_enc=enc,
        api_key_nonce=nonce,
        is_primary=True,
        priority=0,
        enabled=True,
    )
    db.add(channel)
    db.commit()
    yield channel
    ai_client.TRANSPORT = None


def mock_ai_payload(monkeypatch, payload: dict) -> None:
    def handler(request):
        body = json.loads(request.content)
        image_url = body["messages"][0]["content"][1]["image_url"]["url"]
        assert image_url.startswith("data:image/jpeg;base64,")
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(payload, ensure_ascii=False)}}],
                "usage": {"prompt_tokens": 111, "completion_tokens": 22},
            },
        )

    monkeypatch.setattr(ai_client, "TRANSPORT", httpx.MockTransport(handler))


def jpeg_bytes(color=(200, 30, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (800, 600), color).save(buffer, "JPEG")
    return buffer.getvalue()


def ai_payload(**overrides) -> dict:
    data = {
        "invoice_type": "数电票普票",
        "invoice_number": NUMBER,
        "invoice_code": None,
        "seller_name": SELLER,
        "seller_tax_no": SELLER_ID,
        "buyer_name": BUYER,
        "buyer_tax_no": BUYER_ID,
        "issue_date": "2026-02-11",
        "amount_cents": 2651,
        "tax_cents": 80,
        "total_cents": 2731,
        "total_in_words": "贰拾柒圆叁角壹分",
        "items": [
            {"name": "客运服务费", "tax_category": "运输服务", "tax_rate": "3%", "amount_cents": 2651, "tax_cents": 80}
        ],
        "category": "交通",
        "confidence": 97,
    }
    data.update(overrides)
    return data


def test_train_ticket_ai_import_dedupes_by_nonvat_fingerprint(db, storage, ai_channel, monkeypatch):
    """AI 识别的火车票走 NONVAT 指纹防重：本人重传、他人重传都被拦，
    他人看到的提示不带先导入者姓名，被拦文件不扣配额、不留文件。"""
    user_a = make_user(db, "empa", name="员工甲")
    user_b = make_user(db, "empb", name="员工乙")
    rules.seed(db, user_a.id)
    db.commit()
    mock_ai_payload(
        monkeypatch,
        ai_payload(
            invoice_type="火车票",
            invoice_number="E123456789",
            seller_name="中国铁路",
            seller_tax_no=None,
            buyer_name="员工甲",
            buyer_tax_no=None,
            amount_cents=2651,
            tax_cents=0,
            total_cents=2651,
            total_in_words="贰拾陆圆伍角壹分",
            items=[
                {
                    "name": "铁路客运服务费",
                    "tax_category": "旅客运输服务",
                    "tax_rate": None,
                    "amount_cents": 2651,
                    "tax_cents": 0,
                }
            ],
        ),
    )

    first = import_one(db, storage, user_a, "火车票.jpg", jpeg_bytes((200, 30, 30)))
    assert first.result == "ok", first.message
    invoice = db.get(Invoice, first.invoice_id)
    assert (invoice.status, invoice.parse_method, invoice.buyer_kind) == ("available", "ai", "self")
    assert invoice.fingerprint == "NONVAT:火车票:E123456789"
    assert invoice.category == "交通"

    again = import_one(db, storage, user_a, "火车票重拍.jpg", jpeg_bytes((30, 200, 30)))
    assert (again.result, again.invoice_id) == ("duplicate_invoice", None)
    assert "你已经导入过" in again.message

    other = import_one(db, storage, user_b, "乙的火车票.jpg", jpeg_bytes((30, 30, 200)))
    assert (other.result, other.invoice_id) == ("duplicate_invoice", None)
    assert "员工甲" not in other.message
    assert db.scalar(select(func.count()).select_from(Invoice)) == 1
    db.refresh(user_b)
    assert user_b.storage_used_bytes == 0


# ---------------------------------------------------------------- C6 红字拦截


@pytest.mark.parametrize(
    "overrides",
    [
        # 标准红字：金额、税额、价税合计全负
        {
            "amount_cents": -2651,
            "tax_cents": -80,
            "total_cents": -2731,
            "items": [
                {
                    "name": "客运服务费",
                    "tax_category": "运输服务",
                    "tax_rate": "3%",
                    "amount_cents": -2651,
                    "tax_cents": -80,
                }
            ],
        },
        # 金额为负但价税合计被模型读成正数（符号不一致）：仍按红字拦，不许入池待复核蒙混
        {"amount_cents": -2651, "tax_cents": 80, "total_cents": 2731},
        # 价税合计为负但金额为正：同样拦
        {"amount_cents": 2651, "tax_cents": 80, "total_cents": -2731},
    ],
    ids=["all-negative", "amount-negative-total-positive", "total-negative-amount-positive"],
)
def test_ai_red_invoice_variants_are_blocked(db, storage, ai_channel, monkeypatch, overrides):
    """C6/R15：AI 路径与直读路径同口径执行红字拦截。被拦文件不入池、
    不扣配额、不留文件，但 AI 用量照常记（成功调用）。"""
    user = make_user(db, "zhang", name="张三")
    rules.seed(db, user.id)
    db.commit()
    mock_ai_payload(monkeypatch, ai_payload(**overrides))

    item = import_one(db, storage, user, "红字票.jpg", jpeg_bytes())
    assert (item.result, item.invoice_id) == ("red_invoice", None), item.message
    assert "红字发票不入池" in item.message
    assert db.scalar(select(func.count()).select_from(Invoice)) == 0
    usage = db.scalars(select(AiUsageLog)).one()
    assert usage.ok is True and usage.invoice_id is None
    db.refresh(user)
    assert user.storage_used_bytes == 0
    files_root = storage.root / "files"
    assert not files_root.exists() or not any(path.is_file() for path in files_root.rglob("*"))


def test_ai_tax_only_negative_goes_to_review_never_available(db, storage, ai_channel, monkeypatch):
    """只有税额为负（更像模型读错符号而非整张红字）：可以进待复核人工确认，
    但绝不能直接 available 被报销；金额字段应记未知而不是负数落库。"""
    user = make_user(db, "zhang", name="张三")
    rules.seed(db, user.id)
    db.commit()
    mock_ai_payload(
        monkeypatch,
        ai_payload(
            amount_cents=2651,
            tax_cents=-80,
            total_cents=2571,
            total_in_words="贰拾伍圆柒角壹分",
            items=[
                {
                    "name": "客运服务费",
                    "tax_category": "运输服务",
                    "tax_rate": "3%",
                    "amount_cents": 2651,
                    "tax_cents": -80,
                }
            ],
        ),
    )
    item = import_one(db, storage, user, "税额负号.jpg", jpeg_bytes())
    assert item.result == "review", item.message
    invoice = db.get(Invoice, item.invoice_id)
    assert invoice.status == "pending_review"
    assert (invoice.amount_cents, invoice.tax_cents, invoice.total_cents) == (None, None, None)


@pytest.mark.xfail(
    strict=True,
    reason="QA-D1：AI 明确返回 invoice_type 含「红字」但金额为正（模型按绝对值读数）时，"
    "importer 只看金额符号，红字票被当蓝字入池 available，违反 C6/R15；"
    "应在 AI 路径同时拦截 invoice_type 含红字，提示词也应要求红字金额带负号",
)
def test_ai_red_invoice_type_with_positive_amounts_is_blocked(db, storage, ai_channel, monkeypatch):
    user = make_user(db, "zhang", name="张三")
    rules.seed(db, user.id)
    db.commit()
    mock_ai_payload(monkeypatch, ai_payload(invoice_type="红字数电票普票"))
    item = import_one(db, storage, user, "红字正金额.jpg", jpeg_bytes())
    assert (item.result, item.invoice_id) == ("red_invoice", None), item.message
    assert db.scalar(select(func.count()).select_from(Invoice)) == 0


def test_red_flushed_held_invoice_cannot_be_released_or_locked(client, db):
    """被红冲的 held 票：财务/管理员改抬头放行 409、锁进批次失败、
    走复核接口 409；改分类这种无害操作可以，但状态必须仍是 held。"""
    user = make_user(db, "zhang", name="张三")
    make_user(db, "fin", role="finance")
    make_user(db, "boss", role="admin")
    headers = headers_of(client, "zhang")
    held = make_invoice(
        db,
        user,
        status="held",
        buyer_kind="other",
        buyer_name="别家公司",
        red_flushed_at=datetime(2026, 12, 20, tzinfo=UTC),
    )
    url = f"/api/v1/invoices/{held.id}"
    for role in ("fin", "boss"):
        refused = client.patch(url, headers=headers_of(client, role), json={"buyer_kind": "company"})
        assert refused.status_code == 409 and "已被红冲" in refused.json()["message"], role
    db.expire_all()
    row = db.get(Invoice, held.id)
    assert (row.status, row.buyer_kind) == ("held", "other")

    patched = client.patch(url, headers=headers_of(client, "fin"), json={"category": "住宿"})
    assert patched.status_code == 200 and patched.json()["status"] == "held"

    review = client.post(
        f"{url}/review", headers=headers, json={"fields": {**TRAIN_FIELDS, "invoice_type": "数电票普票"}}
    )
    assert review.status_code == 409

    refused = client.post(
        "/api/v1/batches",
        headers=headers,
        json={"source_mode": "A", "title": "锁红冲票", "voucher_type": "simaa", "invoice_ids": [held.id]},
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["invoice_ids"] == [held.id]

    good = make_invoice(db, user)
    mixed = client.post(
        "/api/v1/batches",
        headers=headers,
        json={"source_mode": "A", "title": "混锁", "voucher_type": "simaa", "invoice_ids": [good.id, held.id]},
    )
    assert mixed.status_code == 201 and mixed.json()["failed_invoice_ids"] == [held.id]
    db.expire_all()
    row = db.get(Invoice, held.id)
    assert row.status == "held" and row.locked_by_batch_id is None


@pytest.mark.xfail(
    strict=True,
    reason="QA-D3：red_flushed_at 非空但 status 仍为 available 的票（红冲到达时票不在 held，"
    "或历史脏数据）能被正常锁进批次；锁票条件应同时排除 red_flushed_at 非空",
)
def test_red_flushed_available_invoice_cannot_be_locked(client, db):
    user = make_user(db, "zhang", name="张三")
    headers = headers_of(client, "zhang")
    flushed = make_invoice(db, user, status="available", red_flushed_at=datetime(2026, 12, 20, tzinfo=UTC))
    refused = client.post(
        "/api/v1/batches",
        headers=headers,
        json={"source_mode": "A", "title": "锁已红冲票", "voucher_type": "simaa", "invoice_ids": [flushed.id]},
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["invoice_ids"] == [flushed.id]
    db.expire_all()
    assert db.get(Invoice, flushed.id).status != "draft_locked"


@pytest.mark.xfail(
    strict=True,
    reason="QA-D3：票在草稿里被红冲（draft_locked + red_flushed_at 非空，importer 的 "
    "HOLDABLE 不含 draft_locked）后，submit/archive 不查 red_flushed_at，"
    "已红冲的票仍能提交并归档报销；提交/归档校验应拦截批次内被红冲的票",
)
def test_red_flushed_draft_locked_invoice_blocks_submit_and_archive(client, db):
    user = make_user(db, "zhang", name="张三")
    make_user(db, "fin", role="finance")
    headers, finance = headers_of(client, "zhang"), headers_of(client, "fin")
    invoice = make_invoice(db, user)
    batch = create_batch(
        client,
        headers,
        {"source_mode": "A", "title": "草稿中被红冲", "voucher_type": "simaa", "invoice_ids": [invoice.id]},
    )
    url = f"/api/v1/batches/{batch['id']}"
    # 红字票在草稿期间到达：蓝字记 red_flushed_at，但状态仍是 draft_locked
    row = db.get(Invoice, invoice.id)
    row.red_flushed_at = datetime(2026, 12, 20, tzinfo=UTC)
    db.commit()

    refused = client.post(f"{url}/submit", headers=headers)
    assert refused.status_code == 409, refused.text
    assert client.get(url, headers=headers).json()["status"] == "draft"
    db.expire_all()
    assert db.get(Invoice, invoice.id).status == "draft_locked"
    # 归档同样不能绕过（草稿未提交时归档本就 409，这里断言它不会变成 archived）
    assert client.post(f"{url}/archive", headers=finance).status_code == 409
    assert client.get(url, headers=headers).json()["status"] == "draft"
