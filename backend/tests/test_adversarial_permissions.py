"""AI-4 对抗测试：三角色越权矩阵（员工 A / 员工 B / 财务 / 管理员 / 未登录）。

口径依据：docs/10 第 2 节 C2（员工传自己 user_id 放行、传他人 403）、
docs/05 接口清单的权限列、docs/07 通用验收「员工无法通过改地址或参数看到
别人的发票和批次」。

原则：每个越权尝试除了断言状态码，还断言目标数据没有被改动、错误响应里
不泄漏对方的票号 / 姓名 / 备注。财务与管理员的合法权限同时断言为 200，
避免把「全都 403」误当成安全。

已知缺陷用 xfail(strict=True) 标记并注明缺陷编号，修复后会 XPASS 报错，
提醒 AI-0 把标记摘掉；缺陷详情见 AI-4 交给 AI-0 的缺陷单。
"""

import hashlib
import itertools
from datetime import date

import pytest
from sqlalchemy import select

from app.models import AiModelConfig, AuditLog, ImportItem, ImportTask, Invoice, InvoiceFile, User
from tests.conftest import bearer, login, make_user
from tests.factories import BUYER, BUYER_ID, SELLER, SELLER_ID, esh_pdf

PASSWORD = "password123"
_counter = itertools.count(1)

# A 的票上独有的标记串：越权响应里出现任何一个都算泄漏
A_SECRET_SELLER = "甲独有销方有限公司"
A_SECRET_REMARK = "甲的私密备注-勿泄漏"


def headers_of(client, username: str) -> dict:
    return bearer(login(client, username, PASSWORD))


def make_invoice(db, user, *, status="available", category="交通", total=10000, seller=None, **overrides) -> Invoice:
    number = f"26{next(_counter):018d}"
    invoice = Invoice(
        user_id=user.id,
        status=status,
        parse_method="direct",
        layout_type="esh_pdf",
        invoice_type="数电票普票",
        invoice_number=number,
        fingerprint=f"ELEC:{number}",
        seller_name=seller or SELLER,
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


def attach_pdf(db, storage, user, invoice, data: bytes) -> InvoiceFile:
    folder = storage.root / "files" / f"u{user.id}"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{invoice.id}-pdf.pdf"
    (folder / name).write_bytes(data)
    row = InvoiceFile(
        invoice_id=invoice.id,
        user_id=user.id,
        kind="pdf",
        file_path=f"u{user.id}/{name}",
        file_size_bytes=len(data),
        file_sha256=hashlib.sha256(data + str(invoice.id).encode()).hexdigest(),
    )
    db.add(row)
    db.commit()
    return row


def create_a_batch(client, headers, invoice_ids, **extra) -> dict:
    body = {"source_mode": "A", "title": "甲的差旅", "voucher_type": "simaa", "invoice_ids": invoice_ids}
    body.update(extra)
    resp = client.post("/api/v1/batches", headers=headers, json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.fixture
def actors(client, db):
    """四个角色 + 各自的请求头。员工 A 是数据主人，B 是同级越权者。"""
    users = {
        "a": make_user(db, "empa", name="员工甲"),
        "b": make_user(db, "empb", name="员工乙"),
        "fin": make_user(db, "fin", role="finance", name="财务丙"),
        "admin": make_user(db, "boss", role="admin", name="管理员丁"),
    }
    heads = {key: headers_of(client, user.username) for key, user in users.items()}
    return users, heads


def assert_no_leak(resp, invoice: Invoice) -> None:
    for secret in (invoice.invoice_number, A_SECRET_SELLER, A_SECRET_REMARK, "员工甲"):
        assert secret not in resp.text, f"越权响应泄漏了 {secret!r}：{resp.text[:300]}"


# ---------------------------------------------------------------- 发票读权限


def test_invoice_list_and_summary_scope_matrix(client, db, actors):
    users, heads = actors
    a_inv = make_invoice(db, users["a"], seller=A_SECRET_SELLER, remark=A_SECRET_REMARK)
    make_invoice(db, users["a"], status="held", buyer_kind="other")
    b_inv = make_invoice(db, users["b"])
    a_id, b_id = users["a"].id, users["b"].id

    # 未登录
    assert client.get("/api/v1/invoices").status_code == 401
    assert client.get("/api/v1/invoices/summary").status_code == 401

    # 不带 user_id：员工只看自己，财务/管理员看全部
    mine = client.get("/api/v1/invoices", headers=heads["a"]).json()
    assert {item["user_id"] for item in mine["items"]} == {a_id} and mine["total"] == 2
    theirs = client.get("/api/v1/invoices", headers=heads["b"]).json()
    assert [item["id"] for item in theirs["items"]] == [b_inv.id]
    for role in ("fin", "admin"):
        everyone = client.get("/api/v1/invoices", headers=heads[role]).json()
        assert everyone["total"] == 3, role

    # 口径 C2：员工传自己 user_id 放行，传他人 403（列表与汇总一致）
    own = client.get("/api/v1/invoices", headers=heads["a"], params={"user_id": a_id})
    assert own.status_code == 200 and own.json()["total"] == 2
    for params in ({"user_id": b_id}, {"user_id": 999999}):
        refused = client.get("/api/v1/invoices", headers=heads["a"], params=params)
        assert refused.status_code == 403 and refused.json()["code"] == "FORBIDDEN"
        assert client.get("/api/v1/invoices/summary", headers=heads["a"], params=params).status_code == 403
    assert client.get("/api/v1/invoices", headers=heads["b"], params={"user_id": a_id}).status_code == 403

    # 财务/管理员按人筛选
    for role in ("fin", "admin"):
        picked = client.get("/api/v1/invoices", headers=heads[role], params={"user_id": a_id}).json()
        assert picked["total"] == 2 and all(item["user_id"] == a_id for item in picked["items"]), role

    # 汇总口径与列表一致：A 只统计自己（1 可用 + 1 暂停），财务统计全部
    summary_a = client.get("/api/v1/invoices/summary", headers=heads["a"]).json()
    assert (summary_a["available"], summary_a["held"]) == (1, 1)
    summary_own = client.get("/api/v1/invoices/summary", headers=heads["a"], params={"user_id": a_id}).json()
    assert summary_own == summary_a
    summary_fin = client.get("/api/v1/invoices/summary", headers=heads["fin"]).json()
    assert (summary_fin["available"], summary_fin["held"]) == (2, 1)

    # 搜索也不能绕过范围：B 用 A 的独有销方/票号搜，什么都搜不到；
    # 财务可以按报销人姓名搜（docs/05 明示），员工搜姓名无此通道
    for q in (A_SECRET_SELLER, a_inv.invoice_number, "员工甲"):
        found = client.get("/api/v1/invoices", headers=heads["b"], params={"q": q}).json()
        assert found["total"] == 0, q
    by_owner = client.get("/api/v1/invoices", headers=heads["fin"], params={"q": "员工甲"}).json()
    assert by_owner["total"] == 2


def test_invoice_detail_and_original_file_matrix(client, db, storage, actors):
    users, heads = actors
    data = esh_pdf()
    invoice = make_invoice(db, users["a"], seller=A_SECRET_SELLER, remark=A_SECRET_REMARK)
    attach_pdf(db, storage, users["a"], invoice, data)
    detail_url = f"/api/v1/invoices/{invoice.id}"
    file_url = f"{detail_url}/file"

    assert client.get(detail_url).status_code == 401
    assert client.get(file_url).status_code == 401

    refused = client.get(detail_url, headers=heads["b"])
    assert refused.status_code == 403
    assert_no_leak(refused, invoice)
    refused_file = client.get(file_url, headers=heads["b"])
    assert refused_file.status_code == 403
    assert refused_file.content != data and A_SECRET_SELLER not in refused_file.text

    for role in ("a", "fin", "admin"):
        detail = client.get(detail_url, headers=heads[role])
        assert detail.status_code == 200 and detail.json()["invoice_number"] == invoice.invoice_number, role
        original = client.get(file_url, headers=heads[role])
        assert original.status_code == 200 and original.content == data, role

    # 不存在的票对谁都是 404，不用 403/404 差异探活他人的票号段
    for role in ("a", "b", "fin", "admin"):
        assert client.get("/api/v1/invoices/999999", headers=heads[role]).status_code == 404, role


@pytest.mark.xfail(
    strict=True,
    reason="QA-D2：similar 接口把他人已报销票的姓名/票号/备注整行返回给普通员工，"
    "与「重复票不显示别人的姓名」的既定原则冲突；应过滤为本人或匿名化，财务保留全量",
)
def test_similar_invoices_must_not_identify_other_employees(client, db, actors):
    users, heads = actors
    mine = make_invoice(db, users["a"], total=2731)
    # B 有一张同销方、同金额、日期相近的已报销票，带独有备注
    other = make_invoice(
        db, users["b"], status="reimbursed", total=2731, seller=A_SECRET_SELLER, remark=A_SECRET_REMARK
    )
    resp = client.get(f"/api/v1/invoices/{mine.id}/similar", headers=heads["a"])
    assert resp.status_code == 200, resp.text
    # 软预警可以提示「有相似已报销票」，但不能把对方是谁、票号、备注交出来
    assert "员工乙" not in resp.text
    assert other.invoice_number not in resp.text
    assert A_SECRET_REMARK not in resp.text
    # 财务查同一张票应能看到全量，便于核对疑似重复报销
    finance_view = client.get(f"/api/v1/invoices/{mine.id}/similar", headers=heads["fin"])
    assert other.id in [item["id"] for item in finance_view.json()["items"]]


def test_similar_endpoint_itself_requires_owner_or_finance(client, db, actors):
    users, heads = actors
    invoice = make_invoice(db, users["a"], seller=A_SECRET_SELLER, remark=A_SECRET_REMARK)
    url = f"/api/v1/invoices/{invoice.id}/similar"
    assert client.get(url).status_code == 401
    refused = client.get(url, headers=heads["b"])
    assert refused.status_code == 403
    assert_no_leak(refused, invoice)
    for role in ("a", "fin", "admin"):
        assert client.get(url, headers=heads[role]).status_code == 200, role


# ---------------------------------------------------------------- 发票写权限


def test_invoice_patch_and_held_release_matrix(client, db, actors):
    users, heads = actors
    invoice = make_invoice(db, users["a"], category="交通", remark="原备注")
    url = f"/api/v1/invoices/{invoice.id}"

    assert client.patch(url, json={"remark": "未登录改"}).status_code == 401
    refused = client.patch(url, headers=heads["b"], json={"category": "餐饮", "remark": "乙改的"})
    assert refused.status_code == 403
    db.expire_all()
    unchanged = db.get(Invoice, invoice.id)
    assert (unchanged.category, unchanged.remark) == ("交通", "原备注")

    # 本人、财务、管理员都能改分类/备注
    assert client.patch(url, headers=heads["a"], json={"remark": "甲改的"}).status_code == 200
    assert client.patch(url, headers=heads["fin"], json={"category": "住宿"}).status_code == 200
    assert client.patch(url, headers=heads["admin"], json={"category": "交通"}).status_code == 200

    # 放行抬头异常（改 buyer_kind）：只有财务/管理员；本人也不行，
    # 且「分类+放行」打包提交时整单拒绝，分类不许先落库
    held = make_invoice(db, users["a"], status="held", buyer_kind="other", category="其他")
    held_url = f"/api/v1/invoices/{held.id}"
    for role in ("a", "b"):
        refused = client.patch(held_url, headers=heads[role], json={"category": "餐饮", "buyer_kind": "company"})
        assert refused.status_code == 403, role
        db.expire_all()
        row = db.get(Invoice, held.id)
        assert (row.status, row.buyer_kind, row.category) == ("held", "other", "其他"), role
    released = client.patch(held_url, headers=heads["fin"], json={"buyer_kind": "company"})
    assert released.status_code == 200 and released.json()["status"] == "available"

    held2 = make_invoice(db, users["a"], status="held", buyer_kind="other")
    released2 = client.patch(f"/api/v1/invoices/{held2.id}", headers=heads["admin"], json={"buyer_kind": "self"})
    assert released2.status_code == 200 and released2.json()["status"] == "available"


def test_invoice_review_matrix(client, db, actors):
    users, heads = actors
    fields = {
        "invoice_type": "数电票普票",
        "invoice_number": "26987654321012345678",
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
    }

    def pending() -> Invoice:
        return make_invoice(
            db,
            users["a"],
            status="pending_review",
            invoice_number=None,
            fingerprint=f"IMG:{next(_counter):064d}",
            amount_cents=None,
            tax_cents=None,
            total_cents=None,
            category=None,
            category_source=None,
        )

    # 他人复核：403 且票仍是待复核、指纹没被改写
    victim = pending()
    refused = client.post(f"/api/v1/invoices/{victim.id}/review", headers=heads["b"], json={"fields": fields})
    assert refused.status_code == 403
    assert client.post(f"/api/v1/invoices/{victim.id}/review", json={"fields": fields}).status_code == 401
    db.expire_all()
    row = db.get(Invoice, victim.id)
    assert row.status == "pending_review" and row.invoice_number is None

    # 本人复核自己的待复核票：放行（docs/05 权限列「本人或财务」）
    own = client.post(f"/api/v1/invoices/{victim.id}/review", headers=heads["a"], json={"fields": fields})
    assert own.status_code == 200 and own.json()["status"] == "available", own.text

    # 财务、管理员复核他人的：放行（各自一张，指纹互不冲突）
    for role, number in (("fin", "26111111111111111111"), ("admin", "26222222222222222222")):
        target = pending()
        body = {"fields": {**fields, "invoice_number": number}}
        resp = client.post(f"/api/v1/invoices/{target.id}/review", headers=heads[role], json=body)
        assert resp.status_code == 200 and resp.json()["status"] == "available", (role, resp.text)


def test_invoice_delete_matrix(client, db, storage, actors):
    users, heads = actors

    def deletable() -> Invoice:
        invoice = make_invoice(db, users["a"])
        attach_pdf(db, storage, users["a"], invoice, esh_pdf(number=invoice.invoice_number))
        return invoice

    victim = deletable()
    url = f"/api/v1/invoices/{victim.id}"
    assert client.delete(url).status_code == 401
    assert client.delete(url, headers=heads["b"]).status_code == 403
    db.expire_all()
    assert db.get(Invoice, victim.id) is not None  # 越权删除没生效

    # 本人、财务、管理员各删一张未被批次用过的票
    assert client.delete(url, headers=heads["a"]).status_code == 204
    for role in ("fin", "admin"):
        target = deletable()
        assert client.delete(f"/api/v1/invoices/{target.id}", headers=heads[role]).status_code == 204, role
        db.expire_all()
        assert db.get(Invoice, target.id) is None, role

    # 已被批次锁定的票：连本人和财务都删不掉（409），票和绑定都在
    locked = make_invoice(db, users["a"])
    batch = create_a_batch(client, heads["a"], [locked.id])
    for role in ("a", "fin", "admin"):
        assert client.delete(f"/api/v1/invoices/{locked.id}", headers=heads[role]).status_code == 409, role
    db.expire_all()
    row = db.get(Invoice, locked.id)
    assert row.status == "draft_locked" and row.locked_by_batch_id == batch["id"]


def test_cannot_lock_someone_elses_invoice_into_a_batch(client, db, actors):
    users, heads = actors
    a_inv = make_invoice(db, users["a"])
    b_inv = make_invoice(db, users["b"])

    # B 勾 A 的票建批次：锁不上进失败清单，整单 409，A 的票纹丝不动
    refused = client.post(
        "/api/v1/batches",
        headers=heads["b"],
        json={"source_mode": "A", "title": "偷票", "voucher_type": "simaa", "invoice_ids": [a_inv.id]},
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["invoice_ids"] == [a_inv.id]

    # 财务/管理员也不能把员工的票锁进自己名下的批次（锁票只认批次主人）
    for role in ("fin", "admin"):
        refused = client.post(
            "/api/v1/batches",
            headers=heads[role],
            json={"source_mode": "A", "title": "代锁", "voucher_type": "simaa", "invoice_ids": [a_inv.id]},
        )
        assert refused.status_code == 409, role

    # 混勾自己+他人的：自己的锁上，他人的进失败清单且不被锁
    mixed = client.post(
        "/api/v1/batches",
        headers=heads["b"],
        json={"source_mode": "A", "title": "混勾", "voucher_type": "simaa", "invoice_ids": [b_inv.id, a_inv.id]},
    )
    assert mixed.status_code == 201, mixed.text
    assert mixed.json()["failed_invoice_ids"] == [a_inv.id]
    db.expire_all()
    assert db.get(Invoice, a_inv.id).status == "available"
    assert db.get(Invoice, b_inv.id).status == "draft_locked"


# ---------------------------------------------------------------- 批次权限


def test_batch_list_detail_and_outputs_matrix(client, db, storage, actors):
    users, heads = actors
    invoice = make_invoice(db, users["a"], seller=A_SECRET_SELLER, remark=A_SECRET_REMARK)
    attach_pdf(db, storage, users["a"], invoice, esh_pdf(number=invoice.invoice_number))
    batch = create_a_batch(client, heads["a"], [invoice.id])
    b_batch = create_a_batch(client, heads["b"], [make_invoice(db, users["b"]).id])
    a_id, b_id = users["a"].id, users["b"].id
    url = f"/api/v1/batches/{batch['id']}"

    assert client.get("/api/v1/batches").status_code == 401
    assert client.get(url).status_code == 401

    # 列表范围 + C2 同口径：员工传自己放行、传他人 403
    assert [item["id"] for item in client.get("/api/v1/batches", headers=heads["a"]).json()["items"]] == [batch["id"]]
    assert client.get("/api/v1/batches", headers=heads["a"], params={"user_id": a_id}).status_code == 200
    assert client.get("/api/v1/batches", headers=heads["a"], params={"user_id": b_id}).status_code == 403
    assert client.get("/api/v1/batches", headers=heads["b"], params={"user_id": a_id}).status_code == 403
    for role in ("fin", "admin"):
        everyone = client.get("/api/v1/batches", headers=heads[role]).json()
        assert {item["id"] for item in everyone["items"]} == {batch["id"], b_batch["id"]}, role
        picked = client.get("/api/v1/batches", headers=heads[role], params={"user_id": a_id}).json()
        assert [item["id"] for item in picked["items"]] == [batch["id"]], role

    # 详情：B 403 且不泄漏批次号/票面信息；本人、财务、管理员 200
    refused = client.get(url, headers=heads["b"])
    assert refused.status_code == 403
    assert batch["batch_no"] not in refused.text
    assert_no_leak(refused, invoice)
    for role in ("a", "fin", "admin"):
        assert client.get(url, headers=heads[role]).status_code == 200, role

    # 三件套导出 + 生成历史：同详情口径（本人或财务），B 与未登录拿不到文件
    for kind in ("merged-pdf", "detail-xlsx", "voucher"):
        assert client.post(f"{url}/outputs/{kind}", json={}).status_code == 401, kind
        refused = client.post(f"{url}/outputs/{kind}", headers=heads["b"], json={})
        assert refused.status_code == 403, kind
        assert not refused.content.startswith(b"%PDF") and not refused.content.startswith(b"PK"), kind
    assert client.get(f"{url}/outputs", headers=heads["b"]).status_code == 403
    for role in ("a", "fin", "admin"):
        generated = client.post(f"{url}/outputs/detail-xlsx", headers=heads[role], json={})
        assert generated.status_code == 200 and generated.content.startswith(b"PK"), role
        assert client.get(f"{url}/outputs", headers=heads[role]).status_code == 200, role
    merged = client.post(f"{url}/outputs/merged-pdf", headers=heads["fin"], json={})
    assert merged.status_code == 200 and merged.content.startswith(b"%PDF")
    voucher = client.post(f"{url}/outputs/voucher", headers=heads["admin"], json={})
    assert voucher.status_code == 200 and voucher.content.startswith(b"%PDF")


def test_batch_mutations_are_owner_only_even_for_finance(client, db, actors):
    """改草稿是「本人」权限：同级员工、财务、管理员都不能替 A 改/删/提交草稿。"""
    users, heads = actors
    invoice = make_invoice(db, users["a"], category="住宿", total=14000)
    spare = make_invoice(db, users["a"], category="住宿", total=15000)
    created = client.post(
        "/api/v1/batches",
        headers=heads["a"],
        json={
            "source_mode": "B2",
            "title": "甲的B2",
            "voucher_type": "kingdee",
            "rows": [{"row_no": 1, "expense_date": "2026-09-14", "project": "住宿", "lodging_cents": 14000}],
        },
    )
    assert created.status_code == 201, created.text
    batch = created.json()
    cell_id = batch["cells"][0]["id"]
    url = f"/api/v1/batches/{batch['id']}"

    attempts = [
        ("patch", url, {"json": {"title": "被改标题", "loan_cents": 99900}}),
        ("delete", url, {}),
        ("post", f"{url}/invoices", {"json": {"invoice_ids": [spare.id]}}),
        ("delete", f"{url}/invoices/{invoice.id}", {}),
        ("put", f"{url}/allowances", {"json": {"allowances": []}}),
        (
            "put",
            f"{url}/rows",
            {"json": {"rows": [{"row_no": 1, "expense_date": "2026-09-14", "project": "改", "lodging_cents": 1}]}},
        ),
        ("post", f"{url}/match", {}),
        ("get", f"{url}/cells/{cell_id}/candidates", {}),
        ("post", f"{url}/cells/{cell_id}/swap", {"json": {"invoice_ids": [spare.id]}}),
        ("post", f"{url}/cells/{cell_id}/unvouchered", {"json": {"unvouchered": True}}),
        ("post", f"{url}/submit", {}),
        ("post", f"{url}/withdraw", {}),
    ]
    for role in ("b", "fin", "admin"):
        for method, target, kwargs in attempts:
            resp = getattr(client, method)(target, headers=heads[role], **kwargs)
            assert resp.status_code == 403, (role, method, target, resp.status_code, resp.text[:200])

    # 一轮越权尝试之后，批次原样：标题、状态、格子绑定、锁票都没动
    detail = client.get(url, headers=heads["a"]).json()
    assert (detail["title"], detail["status"], detail["grand_total_cents"]) == ("甲的B2", "draft", 14000)
    assert detail["cells"][0]["invoice_ids"] == [invoice.id]
    db.expire_all()
    assert db.get(Invoice, invoice.id).status == "draft_locked"
    assert db.get(Invoice, spare.id).status == "available"

    # 本人操作不受影响
    assert client.get(f"{url}/cells/{cell_id}/candidates", headers=heads["a"]).status_code == 200
    assert client.patch(url, headers=heads["a"], json={"loan_cents": 10000}).status_code == 200
    assert client.post(f"{url}/submit", headers=heads["a"]).status_code == 200


def test_batch_return_archive_unarchive_are_finance_only(client, db, actors):
    users, heads = actors

    def submitted_batch() -> dict:
        invoice = make_invoice(db, users["a"])
        batch = create_a_batch(client, heads["a"], [invoice.id])
        assert client.post(f"/api/v1/batches/{batch['id']}/submit", headers=heads["a"]).status_code == 200
        return batch

    # 退回：本人和同级员工不行，财务可以
    batch = submitted_batch()
    url = f"/api/v1/batches/{batch['id']}"
    for role in ("a", "b"):
        assert client.post(f"{url}/return", headers=heads[role], json={"reason": "越权退回"}).status_code == 403, role
        assert client.post(f"{url}/archive", headers=heads[role]).status_code == 403, role
    assert client.get(url, headers=heads["a"]).json()["status"] == "submitted"
    assert client.post(f"{url}/return", headers=heads["fin"], json={"reason": "票据不全"}).status_code == 200

    # 归档：财务、管理员都可以；撤销归档同口径
    for role in ("fin", "admin"):
        target = submitted_batch()
        target_url = f"/api/v1/batches/{target['id']}"
        assert client.post(f"{target_url}/archive", headers=heads[role]).status_code == 200, role
        for bad in ("a", "b"):
            refused = client.post(f"{target_url}/unarchive", headers=heads[bad], json={"reason": "越权撤销"})
            assert refused.status_code == 403, (role, bad)
        assert client.get(target_url, headers=heads["a"]).json()["status"] == "archived"
        undone = client.post(f"{target_url}/unarchive", headers=heads[role], json={"reason": "金额有误"})
        assert undone.status_code == 200 and undone.json()["status"] == "submitted", role


def test_import_task_visibility_matrix(client, db, actors):
    users, heads = actors
    task = ImportTask(user_id=users["a"].id, source="upload", status="done", total_count=1, done_count=1)
    db.add(task)
    db.flush()
    db.add(ImportItem(task_id=task.id, file_name="甲的票.pdf", result="ok", message="导入成功"))
    db.commit()

    for suffix in ("", "/items"):
        url = f"/api/v1/imports/{task.id}{suffix}"
        assert client.get(url).status_code == 401, suffix
        refused = client.get(url, headers=heads["b"])
        assert refused.status_code == 403, suffix
        assert "甲的票.pdf" not in refused.text, suffix
        for role in ("a", "fin", "admin"):
            assert client.get(url, headers=heads[role]).status_code == 200, (suffix, role)

    # 进度推送同样先验权，B 拿不到事件流
    events = client.get(f"/api/v1/imports/{task.id}/events", headers=heads["b"])
    assert events.status_code == 403
    assert "甲的票.pdf" not in events.text


def test_print_offsets_are_private_per_user(client, db, actors):
    _users, heads = actors
    saved = client.put(
        "/api/v1/print-offsets",
        headers=heads["a"],
        json={"voucher_type": "simaa", "printer_name": "甲的打印机", "offset_x_mm": 1.5, "offset_y_mm": -2.0},
    )
    assert saved.status_code == 200, saved.text
    # 其他人（包括财务/管理员）只能看到自己的校准值，看不到 A 的
    for role in ("b", "fin", "admin"):
        listed = client.get("/api/v1/print-offsets", headers=heads[role]).json()
        assert listed["total"] == 0, role
    mine = client.get("/api/v1/print-offsets", headers=heads["a"]).json()
    assert mine["total"] == 1 and mine["items"][0]["printer_name"] == "甲的打印机"
    assert client.get("/api/v1/print-offsets").status_code == 401


# ---------------------------------------------------------------- 后台权限


def test_rules_read_write_matrix_and_defaults_leak_nothing(client, db, actors):
    _users, heads = actors
    # 全员可读的默认值接口：只回三个非敏感字段，不带公司抬头/分类映射
    assert client.get("/api/v1/rules/defaults").status_code == 401
    for role in ("a", "b", "fin", "admin"):
        defaults = client.get("/api/v1/rules/defaults", headers=heads[role])
        assert defaults.status_code == 200, role
        assert set(defaults.json()) == {"meal_rate_cents", "meal_strategy", "travel_rate_cents"}, role

    # 规则全量读/写：财务+管理员；员工 403 且改动不落库
    assert client.get("/api/v1/admin/rules").status_code == 401
    for role in ("a", "b"):
        assert client.get("/api/v1/admin/rules", headers=heads[role]).status_code == 403, role
        refused = client.put("/api/v1/admin/rules/draft.lock_days", headers=heads[role], json={"days": 1})
        assert refused.status_code == 403, role
    current = {
        rule["key"]: rule["value"] for rule in client.get("/api/v1/admin/rules", headers=heads["fin"]).json()["items"]
    }
    assert current["draft.lock_days"] == {"days": 30}  # 员工的越权改动没生效

    assert client.put("/api/v1/admin/rules/draft.lock_days", headers=heads["fin"], json={"days": 7}).status_code == 200
    assert (
        client.put("/api/v1/admin/rules/draft.lock_days", headers=heads["admin"], json={"days": 14}).status_code == 200
    )
    after = {
        rule["key"]: rule["value"] for rule in client.get("/api/v1/admin/rules", headers=heads["admin"]).json()["items"]
    }
    assert after["draft.lock_days"] == {"days": 14}


def test_ai_model_admin_only_and_key_never_returned(client, db, actors):
    _users, heads = actors
    channel = AiModelConfig(
        name="视觉通道",
        provider="example",
        model="vision-1",
        capability="vision",
        base_url="https://example.invalid/v1",
        api_key_enc="Q0lQSEVSVEVYVC1TRUNSRVQ=",
        api_key_nonce="00" * 12,
        is_primary=True,
        priority=0,
        enabled=True,
    )
    db.add(channel)
    db.commit()
    base = "/api/v1/admin/ai-models"
    body = {
        "name": "越权通道",
        "provider": "example",
        "model": "vision-2",
        "capability": "vision",
        "base_url": "https://example.invalid/v1",
        "api_key": "sk-should-not-be-saved",
    }

    assert client.get(base).status_code == 401
    for role in ("a", "b", "fin"):  # 财务也不能碰 AI 通道
        assert client.get(base, headers=heads[role]).status_code == 403, role
        assert client.post(base, headers=heads[role], json=body).status_code == 403, role
        assert client.patch(f"{base}/{channel.id}", headers=heads[role], json={"enabled": False}).status_code == 403, (
            role
        )
        assert client.delete(f"{base}/{channel.id}", headers=heads[role]).status_code == 403, role
        assert client.post(f"{base}/{channel.id}/test", headers=heads[role]).status_code == 403, role
    db.expire_all()
    row = db.get(AiModelConfig, channel.id)
    assert row is not None and row.enabled is True
    assert db.scalar(select(AiModelConfig.id).where(AiModelConfig.name == "越权通道")) is None

    # 管理员能看能改；响应里绝不出现密文/明文密钥字段
    listed = client.get(base, headers=heads["admin"])
    assert listed.status_code == 200
    assert "Q0lQSEVSVEVYVC1TRUNSRVQ=" not in listed.text
    assert "api_key_enc" not in listed.text and "api_key_nonce" not in listed.text
    patched = client.patch(f"{base}/{channel.id}", headers=heads["admin"], json={"enabled": False})
    assert patched.status_code == 200 and patched.json()["enabled"] is False
    # 密钥解不开时连通测试返回 ok=false 说明原因，而不是 500
    tested = client.post(f"{base}/{channel.id}/test", headers=heads["admin"])
    assert tested.status_code == 200 and tested.json()["ok"] is False
    assert client.delete(f"{base}/{channel.id}", headers=heads["admin"]).status_code == 204


def test_audit_usage_stats_history_and_users_matrix(client, db, actors):
    users, heads = actors
    db.add(
        AuditLog(
            actor_id=users["a"].id,
            action="invoice.update",
            entity_type="invoice",
            entity_id=1,
            detail={"remark": A_SECRET_REMARK},
        )
    )
    db.commit()

    # 审计日志与 AI 用量：仅管理员，财务也不行；错误响应不带审计内容
    for path in ("/api/v1/admin/audit-logs", "/api/v1/admin/ai-usage"):
        assert client.get(path).status_code == 401, path
        for role in ("a", "b", "fin"):
            refused = client.get(path, headers=heads[role])
            assert refused.status_code == 403, (path, role)
            assert A_SECRET_REMARK not in refused.text, (path, role)
        assert client.get(path, headers=heads["admin"]).status_code == 200, path

    # 统计：财务+管理员，员工不行
    assert client.get("/api/v1/admin/stats", headers=heads["a"]).status_code == 403
    for role in ("fin", "admin"):
        assert client.get("/api/v1/admin/stats", headers=heads[role]).status_code == 200, role

    # 历史导入：仅管理员。员工/财务在解析文件之前就被拒
    files = {"file": ("history.xlsx", b"not-an-xlsx", "application/octet-stream")}
    for role in ("a", "b", "fin"):
        refused = client.post(
            "/api/v1/admin/history-import", headers=heads[role], files=files, data={"preview": "true"}
        )
        assert refused.status_code == 403, role

    # 账号管理：仅管理员。财务不能给自己提权、不能重置他人密码、不能建管理员号
    users_url = "/api/v1/admin/users"
    assert client.get(users_url).status_code == 401
    for role in ("a", "b", "fin"):
        assert client.get(users_url, headers=heads[role]).status_code == 403, role
        created = client.post(
            users_url,
            headers=heads[role],
            json={"username": f"evil{role}", "password": "password123", "name": "越权号", "role": "admin"},
        )
        assert created.status_code == 403, role
        promote = client.patch(f"{users_url}/{users[role].id}", headers=heads[role], json={"role": "admin"})
        assert promote.status_code == 403, role
        reset = client.post(
            f"{users_url}/{users['a'].id}/reset-password", headers=heads[role], json={"new_password": "hacked12345"}
        )
        assert reset.status_code == 403, role
    db.expire_all()
    assert db.get(User, users["fin"].id).role == "finance"
    assert db.scalar(select(User.id).where(User.username.like("evil%"))) is None
    # A 的密码没被改掉，原密码仍能登录
    assert login(client, "empa", PASSWORD)

    # 管理员正路：列表、建号、改角色都通
    assert client.get(users_url, headers=heads["admin"]).status_code == 200
    created = client.post(
        users_url,
        headers=heads["admin"],
        json={"username": "newhire", "password": "password123", "name": "新人", "role": "employee"},
    )
    assert created.status_code == 201, created.text
