"""发票池接口：列表、详情、原件下载、改分类、复核、删除、相似票，以及本人和财务的权限。"""

import io
from datetime import UTC, datetime

from sqlalchemy import select
from starlette.datastructures import UploadFile

from app.models import AuditLog, ImportItem, Invoice
from app.services import rules
from app.services.uploads import ingest
from tests.conftest import bearer, login, make_user, run_worker
from tests.factories import BUYER, BUYER_ID, NUMBER, SELLER, SELLER_ID, einvoice_xml, esh_pdf, photo

BASE = "/api/v1/invoices"
PASSWORD = "password123"
OTHER_NUMBER = "26987654321012345678"
THIRD_NUMBER = "26111111111111111111"
COMPANY = {"name": BUYER, "tax_no": BUYER_ID, "legacy_tax_nos": []}

VALID_FIELDS = {
    "invoice_type": "数电票普票",
    "invoice_number": OTHER_NUMBER,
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
        {"name": "客运服务费", "tax_category": "运输服务", "tax_rate": "3%", "amount_cents": 2651, "tax_cents": 80},
    ],
}


def import_files(db, storage, user, files: list[tuple[str, bytes]], company: dict | None = None) -> dict[str, Invoice]:
    """导入几个文件并处理完，返回 {文件名: 发票}。"""
    rules.seed(db, user.id)
    if company is not None:
        rules.set_rule(db, "company.info", company, actor_id=user.id)
    uploads = [UploadFile(file=io.BytesIO(data), filename=name) for name, data in files]
    task = ingest(db, user, storage, uploads)
    run_worker(db, storage)
    found: dict[str, Invoice] = {}
    for item in db.scalars(select(ImportItem).where(ImportItem.task_id == task.id)):
        if item.invoice_id:
            found[item.file_name] = db.get(Invoice, item.invoice_id)
    return found


def headers_of(client, username: str) -> dict:
    return bearer(login(client, username, PASSWORD))


def numbers(client, headers, **params) -> list[str]:
    """按列表接口返回的顺序取出票号。"""
    return [item["invoice_number"] for item in client.get(BASE, headers=headers, params=params).json()["items"]]


def test_list_shows_only_your_own_invoices(client, db, storage):
    zhang, li = make_user(db, "zhang"), make_user(db, "li")
    import_files(db, storage, zhang, [("a.pdf", esh_pdf()), ("b.pdf", esh_pdf(number=OTHER_NUMBER))])
    import_files(db, storage, li, [("c.pdf", esh_pdf(number=THIRD_NUMBER))])

    mine = client.get(BASE, headers=headers_of(client, "zhang")).json()
    assert [item["invoice_number"] for item in mine["items"]] == [OTHER_NUMBER, NUMBER]  # 新导入的在前
    assert all(item["user_id"] == zhang.id for item in mine["items"])
    assert mine["items"][0]["file_kinds"] == ["pdf"]

    make_user(db, "fin", role="finance")
    finance = headers_of(client, "fin")
    assert client.get(BASE, headers=finance).json()["total"] == 3  # 财务能看所有人的
    assert numbers(client, finance, user_id=li.id) == [THIRD_NUMBER]
    assert client.get(BASE, headers=headers_of(client, "zhang"), params={"user_id": li.id}).status_code == 403


def test_employee_can_pass_own_user_id_but_not_others(client, db, storage):
    """口径 C2：员工传 user_id == 自己时放行（200），传他人时 403；汇总接口同理。"""
    zhang, li = make_user(db, "zhang"), make_user(db, "li")
    import_files(db, storage, zhang, [("a.pdf", esh_pdf())])
    import_files(db, storage, li, [("b.pdf", esh_pdf(number=OTHER_NUMBER))])
    headers = headers_of(client, "zhang")

    own = client.get(BASE, headers=headers, params={"user_id": zhang.id})
    assert own.status_code == 200
    assert [item["invoice_number"] for item in own.json()["items"]] == [NUMBER]
    assert client.get(BASE, headers=headers, params={"user_id": li.id}).status_code == 403

    summary = client.get(f"{BASE}/summary", headers=headers, params={"user_id": zhang.id})
    assert summary.status_code == 200
    assert summary.json()["available"] == 1
    assert client.get(f"{BASE}/summary", headers=headers, params={"user_id": li.id}).status_code == 403


def test_list_rows_say_whose_invoice_it_is(client, db, storage):
    """财务看全公司的票时，要能分清是谁的：每一行带报销人姓名。"""
    zhang = make_user(db, "zhang", name="张三")
    li = make_user(db, "li", name="李四")
    import_files(db, storage, zhang, [("a.pdf", esh_pdf())])
    import_files(db, storage, li, [("b.pdf", esh_pdf(number=OTHER_NUMBER))])
    make_user(db, "fin", role="finance")

    rows = client.get(BASE, headers=headers_of(client, "fin")).json()["items"]
    assert {row["invoice_number"]: row["user_name"] for row in rows} == {NUMBER: "张三", OTHER_NUMBER: "李四"}
    detail = client.get(f"{BASE}/{rows[-1]['id']}", headers=headers_of(client, "fin")).json()
    assert detail["user_name"] == "张三" and detail["reviewer_name"] is None


def test_summary_counts_by_status_in_the_callers_scope(client, db, storage):
    """页面顶部的数字：员工只统计自己的，财务和管理员统计全公司的，加 user_id 统计指定人的。"""
    zhang = make_user(db, "zhang")
    li = make_user(db, "li")
    import_files(
        db,
        storage,
        zhang,
        [
            ("a.pdf", esh_pdf()),
            ("b.pdf", esh_pdf(number=OTHER_NUMBER)),
            ("c.jpg", photo()),  # 读不出票面，进待复核
            ("d.pdf", esh_pdf(number=THIRD_NUMBER, buyer="别家公司", buyer_id=SELLER_ID)),
        ],
        company=COMPANY,
    )
    import_files(db, storage, li, [("e.pdf", esh_pdf(number="26222222222222222222"))])
    [held] = [db.get(Invoice, i) for i in db.scalars(select(Invoice.id).where(Invoice.status == "held"))]

    empty = {"pending_review": 0, "available": 0, "draft_locked": 0, "submitted_locked": 0, "reimbursed": 0, "held": 0}
    mine = client.get(f"{BASE}/summary", headers=headers_of(client, "zhang")).json()
    assert mine == {**empty, "available": 2, "pending_review": 1, "held": 1}
    assert client.get(f"{BASE}/summary", headers=headers_of(client, "li")).json() == {**empty, "available": 1}

    make_user(db, "fin", role="finance")
    finance = headers_of(client, "fin")
    assert client.get(f"{BASE}/summary", headers=finance).json() == {
        **empty,
        "available": 3,
        "pending_review": 1,
        "held": 1,
    }
    assert client.get(f"{BASE}/summary", headers=finance, params={"user_id": li.id}).json() == {**empty, "available": 1}
    assert (
        client.get(f"{BASE}/summary", headers=headers_of(client, "zhang"), params={"user_id": li.id}).status_code == 403
    )

    db.refresh(held)
    held.status = "reimbursed"  # 批次功能还没做，直接改状态，看汇总跟着变
    db.commit()
    after = client.get(f"{BASE}/summary", headers=headers_of(client, "zhang")).json()
    assert (after["reimbursed"], after["held"]) == (1, 0)


def test_finance_can_search_by_the_owner_name(client, db, storage):
    """财务看的是全公司的票，关键字能搜报销人姓名；员工搜不到别人的票。"""
    zhang = make_user(db, "zhang", name="张伟")
    li = make_user(db, "li", name="李娜")
    import_files(db, storage, zhang, [("a.pdf", esh_pdf())])
    import_files(db, storage, li, [("b.pdf", esh_pdf(number=OTHER_NUMBER))])
    make_user(db, "fin", role="finance")

    finance = headers_of(client, "fin")
    assert numbers(client, finance, q="张伟") == [NUMBER]
    assert numbers(client, finance, q="李娜") == [OTHER_NUMBER]
    assert numbers(client, finance, q="测试甲") == [OTHER_NUMBER, NUMBER]  # 购买方名称照旧能搜
    assert numbers(client, headers_of(client, "zhang"), q="李娜") == []


def test_list_rows_flag_suspected_duplicates(client, db, storage):
    """列表每一行带“疑似重复”标记：销方和金额相同、日期相近的已报销票。只提示，不拦截。"""
    zhang = make_user(db, "zhang")
    first = import_files(db, storage, zhang, [("a.pdf", esh_pdf())])["a.pdf"]
    first.status = "reimbursed"  # 批次功能还没做，直接改状态
    db.commit()
    later = import_files(db, storage, zhang, [("b.pdf", esh_pdf(number=OTHER_NUMBER, issue_date="2026年02月20日"))])[
        "b.pdf"
    ]

    assert later.status == "available"
    rows = {row["id"]: row for row in client.get(BASE, headers=headers_of(client, "zhang")).json()["items"]}
    assert (rows[later.id]["suspect_duplicate"], rows[first.id]["suspect_duplicate"]) == (True, False)
    similar = client.get(f"{BASE}/{later.id}/similar", headers=headers_of(client, "zhang")).json()
    assert [row["id"] for row in similar["items"]] == [first.id]
    assert similar["total"] == 1


def test_image_downloads_with_its_real_type(client, db, storage):
    """照片落盘时扩展名是统一的；下载时按文件头认出真实类型，浏览器才能直接显示。"""
    zhang = make_user(db, "zhang")
    [invoice] = import_files(db, storage, zhang, [("c.jpg", photo())]).values()
    response = client.get(f"{BASE}/{invoice.id}/file", headers=headers_of(client, "zhang"), params={"kind": "image"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/jpeg")
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("inline;") and disposition.endswith(".jpg")


def test_list_filters_sorting_and_pagination(client, db, storage):
    user = make_user(db, "zhang")
    import_files(
        db,
        storage,
        user,
        [
            ("a.pdf", esh_pdf()),
            ("meal.pdf", esh_pdf(number=OTHER_NUMBER, category="生产生活服务", item_name="餐费")),
            ("bad.pdf", esh_pdf(number=THIRD_NUMBER, total="99.99")),  # 价税合计对不上，进待复核
        ],
    )
    headers = headers_of(client, "zhang")
    assert numbers(client, headers) == [THIRD_NUMBER, OTHER_NUMBER, NUMBER]
    assert numbers(client, headers, category="餐饮") == [OTHER_NUMBER]
    assert numbers(client, headers, status="pending_review") == [THIRD_NUMBER]
    assert numbers(client, headers, status="available,held") == [OTHER_NUMBER, NUMBER]
    assert numbers(client, headers, q="餐") == [OTHER_NUMBER]  # 按明细行的名称搜
    assert numbers(client, headers, q=NUMBER[:8]) == [NUMBER]  # 按票号搜
    assert numbers(client, headers, sort="issue_date:asc") == [NUMBER, OTHER_NUMBER, THIRD_NUMBER]
    dated = client.get(BASE, headers=headers, params={"date_from": "2026-01-01", "date_to": "2026-03-01"}).json()
    assert dated["total"] == 3
    assert client.get(BASE, headers=headers, params={"date_from": "2027-01-01"}).json()["total"] == 0
    paged = client.get(BASE, headers=headers, params={"page": 2, "page_size": 2}).json()
    assert (paged["total"], [item["invoice_number"] for item in paged["items"]]) == (3, [NUMBER])
    assert client.get(BASE, headers=headers, params={"sort": "seller"}).status_code == 400
    assert client.get(BASE, headers=headers, params={"status": "nonsense"}).status_code == 400


def test_detail(client, db, storage):
    user = make_user(db, "zhang", name="张三")
    invoice = import_files(db, storage, user, [("a.pdf", esh_pdf())])["a.pdf"]
    headers = headers_of(client, "zhang")
    detail = client.get(f"{BASE}/{invoice.id}", headers=headers).json()
    assert (detail["status"], detail["total_cents"], detail["category"]) == ("available", 2731, "交通")
    assert detail["user_name"] == "张三"
    assert [(i["line_no"], i["name"], i["total_cents"]) for i in detail["items"]] == [(1, "客运服务费", 2731)]
    assert [(f["kind"], f["page_width_mm"]) for f in detail["files"]] == [("pdf", 210.0)]
    assert detail["extra"]["review_problems"] == []
    assert client.get(f"{BASE}/{invoice.id}").status_code == 401
    missing = client.get(f"{BASE}/99999", headers=headers)
    assert (missing.status_code, missing.json()["code"]) == (404, "NOT_FOUND")


def test_other_employees_cannot_open_your_invoice(client, db, storage):
    user = make_user(db, "zhang")
    invoice = import_files(db, storage, user, [("a.pdf", esh_pdf()), ("a.xml", einvoice_xml())])["a.pdf"]
    make_user(db, "li")
    make_user(db, "fin", role="finance")
    stranger = headers_of(client, "li")
    assert client.get(f"{BASE}/{invoice.id}", headers=stranger).status_code == 403
    assert client.get(f"{BASE}/{invoice.id}/file?kind=pdf", headers=stranger).status_code == 403
    assert client.get(f"{BASE}/{invoice.id}", headers=headers_of(client, "fin")).status_code == 200


def test_download_original_files(client, db, storage):
    pdf, xml = esh_pdf(), einvoice_xml()
    user = make_user(db, "zhang")
    invoice = import_files(db, storage, user, [("a.pdf", pdf), ("a.xml", xml)])["a.xml"]
    headers = headers_of(client, "zhang")
    as_pdf = client.get(f"{BASE}/{invoice.id}/file?kind=pdf", headers=headers)
    assert as_pdf.status_code == 200
    assert as_pdf.headers["content-type"] == "application/pdf"
    assert as_pdf.content == pdf
    assert as_pdf.headers["content-disposition"].startswith("inline; filename*=UTF-8''")
    as_xml = client.get(f"{BASE}/{invoice.id}/file?kind=xml", headers=headers)
    assert (as_xml.status_code, as_xml.content) == (200, xml)
    assert client.get(f"{BASE}/{invoice.id}/file?kind=ofd", headers=headers).status_code == 404
    assert client.get(f"{BASE}/{invoice.id}/file?kind=pdf%2F..%2F..%2Fetc", headers=headers).status_code == 404


def test_update_category_and_remark(client, db, storage):
    user = make_user(db, "zhang")
    invoice = import_files(db, storage, user, [("a.pdf", esh_pdf())])["a.pdf"]
    headers = headers_of(client, "zhang")
    patched = client.patch(f"{BASE}/{invoice.id}", headers=headers, json={"category": "其他", "remark": "打车"})
    assert patched.status_code == 200, patched.text
    assert (patched.json()["category"], patched.json()["category_source"], patched.json()["remark"]) == (
        "其他",
        "manual",
        "打车",
    )
    assert client.patch(f"{BASE}/{invoice.id}", headers=headers, json={"category": "娱乐"}).status_code == 400
    assert client.patch(f"{BASE}/{invoice.id}", headers=headers, json={}).status_code == 400
    assert client.patch(f"{BASE}/{invoice.id}", headers=headers, json={"buyer_kind": "self"}).status_code == 403
    action = db.scalar(
        select(AuditLog.action).where(AuditLog.entity_id == invoice.id, AuditLog.action == "invoice.update")
    )
    assert action == "invoice.update"


def test_invoice_locked_by_a_batch_cannot_be_changed(client, db, storage):
    user = make_user(db, "zhang")
    invoice = import_files(db, storage, user, [("a.pdf", esh_pdf())])["a.pdf"]
    invoice.status = "draft_locked"  # 批次功能还没做，这里直接把状态改成被报销单占用
    db.commit()
    response = client.patch(f"{BASE}/{invoice.id}", headers=headers_of(client, "zhang"), json={"category": "其他"})
    assert (response.status_code, response.json()["code"]) == (409, "STATE_CONFLICT")


def test_finance_releases_an_invoice_held_for_its_buyer_title(client, db, storage):
    user = make_user(db, "zhang")
    make_user(db, "fin", role="finance")
    invoice = import_files(
        db, storage, user, [("a.pdf", esh_pdf(buyer="别家公司", buyer_id=SELLER_ID))], company=COMPANY
    )["a.pdf"]
    assert (invoice.status, invoice.buyer_kind) == ("held", "other")
    released = client.patch(f"{BASE}/{invoice.id}", headers=headers_of(client, "fin"), json={"buyer_kind": "company"})
    assert released.status_code == 200
    assert (released.json()["status"], released.json()["buyer_kind"]) == ("available", "company")


def test_red_flushed_invoice_cannot_be_released_by_changing_buyer_kind(client, db, storage):
    """P2-3 / 口径 C6：被红冲的票禁止通过改抬头从 held 放回 available，返回 409。"""
    user = make_user(db, "zhang")
    make_user(db, "fin", role="finance")
    invoice = import_files(
        db, storage, user, [("a.pdf", esh_pdf(buyer="别家公司", buyer_id=SELLER_ID))], company=COMPANY
    )["a.pdf"]
    assert (invoice.status, invoice.buyer_kind) == ("held", "other")
    invoice.red_flushed_at = datetime(2026, 12, 20, tzinfo=UTC)  # 已被红字发票冲掉
    db.commit()

    response = client.patch(f"{BASE}/{invoice.id}", headers=headers_of(client, "fin"), json={"buyer_kind": "company"})
    assert (response.status_code, response.json()["code"]) == (409, "STATE_CONFLICT")
    assert "已被红冲" in response.json()["message"]
    db.refresh(invoice)
    assert (invoice.status, invoice.buyer_kind) == ("held", "other")


def test_manual_entry_is_reviewed_into_an_available_invoice(client, db, storage):
    user = make_user(db, "zhang")
    invoice = import_files(db, storage, user, [("c.jpg", photo())])["c.jpg"]
    headers = headers_of(client, "zhang")
    before = client.get(f"{BASE}/{invoice.id}", headers=headers).json()
    assert (before["status"], before["parse_method"], before["total_cents"]) == ("pending_review", "manual", None)

    reviewed = client.post(
        f"{BASE}/{invoice.id}/review", headers=headers, json={"fields": VALID_FIELDS, "category": "交通"}
    )
    assert reviewed.status_code == 200, reviewed.text
    body = reviewed.json()
    assert (body["status"], body["category"], body["category_source"], body["reviewer_name"]) == (
        "available",
        "交通",
        "manual",
        "zhang",
    )
    assert (body["invoice_number"], body["total_cents"], body["issue_date"]) == (OTHER_NUMBER, 2731, "2026-02-11")
    assert [item["name"] for item in body["items"]] == ["客运服务费"]
    db.refresh(invoice)
    assert invoice.fingerprint == f"ELEC:{OTHER_NUMBER}"  # 填上票号后指纹按票号重算，以后查重靠它
    assert "needs_manual_entry" not in invoice.extra

    again = client.post(f"{BASE}/{invoice.id}/review", headers=headers, json={"fields": VALID_FIELDS})
    assert again.status_code == 409  # 已经不是待复核了


def test_review_rejects_unresolved_problems(client, db, storage):
    user = make_user(db, "zhang")
    invoice = import_files(db, storage, user, [("c.jpg", photo())])["c.jpg"]
    headers = headers_of(client, "zhang")
    mismatched = {**VALID_FIELDS, "total_cents": 9999}
    broken = client.post(f"{BASE}/{invoice.id}/review", headers=headers, json={"fields": mismatched})
    assert broken.status_code == 400
    assert broken.json()["code"] == "VALIDATION_FAILED"
    assert any("价税合计" in problem for problem in broken.json()["detail"]["problems"])
    assert client.post(f"{BASE}/{invoice.id}/review", headers=headers, json={"fields": {}}).status_code == 400
    db.refresh(invoice)
    assert invoice.status == "pending_review"


def test_review_detects_an_invoice_that_is_already_in_the_pool(client, db, storage):
    user = make_user(db, "zhang")
    import_files(db, storage, user, [("a.pdf", esh_pdf())])  # 票号是 NUMBER
    invoice = import_files(db, storage, user, [("c.jpg", photo())])["c.jpg"]
    response = client.post(
        f"{BASE}/{invoice.id}/review",
        headers=headers_of(client, "zhang"),
        json={"fields": {**VALID_FIELDS, "invoice_number": NUMBER}},
    )
    assert (response.status_code, response.json()["code"]) == (409, "STATE_CONFLICT")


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
    "items": [{"name": "车票", "tax_category": None, "tax_rate": None, "amount_cents": 2651, "tax_cents": 0}],
}


def test_review_of_a_train_ticket_uses_a_nonvat_fingerprint(client, db, storage):
    """P1：非增值税票（火车票）复核时按 NONVAT:类型:票号写指纹，不再写 None 报错；
    第二张同票号的票复核时返回 409。"""
    user = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    first = import_files(db, storage, user, [("t1.jpg", photo())])["t1.jpg"]
    reviewed = client.post(f"{BASE}/{first.id}/review", headers=headers, json={"fields": TRAIN_FIELDS})
    assert reviewed.status_code == 200, reviewed.text
    assert (reviewed.json()["status"], reviewed.json()["invoice_number"]) == ("available", "E123456789")
    db.refresh(first)
    assert first.fingerprint == "NONVAT:火车票:E123456789"

    second = import_files(db, storage, user, [("t2.jpg", photo() + b"\x00")])["t2.jpg"]
    clash = client.post(f"{BASE}/{second.id}/review", headers=headers, json={"fields": TRAIN_FIELDS})
    assert (clash.status_code, clash.json()["code"]) == (409, "STATE_CONFLICT")
    db.refresh(second)
    assert second.status == "pending_review"


def test_reviewed_invoice_with_another_buyer_is_held(client, db, storage):
    user = make_user(db, "zhang", name="张三")
    invoice = import_files(db, storage, user, [("c.jpg", photo())], company=COMPANY)["c.jpg"]
    other_buyer = {**VALID_FIELDS, "buyer_name": "别家公司", "buyer_tax_no": SELLER_ID}
    response = client.post(
        f"{BASE}/{invoice.id}/review", headers=headers_of(client, "zhang"), json={"fields": other_buyer}
    )
    assert response.status_code == 200, response.text
    assert (response.json()["status"], response.json()["buyer_kind"]) == ("held", "other")


def test_finance_can_review_someone_elses_invoice(client, db, storage):
    user = make_user(db, "zhang")
    invoice = import_files(db, storage, user, [("c.jpg", photo())])["c.jpg"]
    make_user(db, "fin", role="finance")
    response = client.post(
        f"{BASE}/{invoice.id}/review", headers=headers_of(client, "fin"), json={"fields": VALID_FIELDS}
    )
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["reviewer_name"]) == ("available", "fin")


def test_delete_removes_files_and_frees_space(client, db, storage):
    user = make_user(db, "zhang")
    make_user(db, "li")
    data = esh_pdf()
    invoice = import_files(db, storage, user, [("a.pdf", data)])["a.pdf"]
    invoice_id, path = invoice.id, invoice.files[0].file_path
    assert storage.resolve(path).is_file()
    db.refresh(user)
    assert user.storage_used_bytes == len(data)

    assert client.delete(f"{BASE}/{invoice_id}", headers=headers_of(client, "li")).status_code == 403
    assert client.delete(f"{BASE}/{invoice_id}", headers=headers_of(client, "zhang")).status_code == 204
    assert db.get(Invoice, invoice_id) is None
    assert not storage.resolve(path).exists()
    db.refresh(user)
    assert user.storage_used_bytes == 0
    deleted = db.scalars(select(AuditLog).where(AuditLog.action == "invoice.delete")).one()
    assert (deleted.entity_id, deleted.detail["invoice_number"]) == (invoice_id, NUMBER)
    # 导入记录留着，但不再指向这张票
    assert [item.invoice_id for item in db.scalars(select(ImportItem))] == [None]


def test_used_space_never_goes_negative(client, db, storage):
    """账目已经对不上（记着的已用空间比文件还小）时删票，已用空间停在 0，不会变成负数。"""
    user = make_user(db, "zhang")
    invoice = import_files(db, storage, user, [("a.pdf", esh_pdf())])["a.pdf"]
    user.storage_used_bytes = 100  # 文件有好几 KB
    db.commit()
    assert client.delete(f"{BASE}/{invoice.id}", headers=headers_of(client, "zhang")).status_code == 204
    db.refresh(user)
    assert user.storage_used_bytes == 0


def test_invoice_used_by_a_batch_cannot_be_deleted(client, db, storage):
    user = make_user(db, "zhang")
    invoice = import_files(db, storage, user, [("a.pdf", esh_pdf())])["a.pdf"]
    invoice.status = "draft_locked"  # 批次功能还没做，这里直接把状态改成被报销单占用
    db.commit()
    response = client.delete(f"{BASE}/{invoice.id}", headers=headers_of(client, "zhang"))
    assert response.status_code == 409
    assert db.get(Invoice, invoice.id) is not None


def test_finance_can_delete_someone_elses_invoice(client, db, storage):
    import_files(db, storage, make_user(db, "zhang"), [("a.pdf", esh_pdf())])
    make_user(db, "fin", role="finance")
    invoice_id = client.get(BASE, headers=headers_of(client, "fin")).json()["items"][0]["id"]
    assert client.delete(f"{BASE}/{invoice_id}", headers=headers_of(client, "fin")).status_code == 204


def test_similar_reimbursed_invoices(client, db, storage):
    user = make_user(db, "zhang")
    first = import_files(db, storage, user, [("a.pdf", esh_pdf())])["a.pdf"]
    first.status, first.reimbursed_at = "reimbursed", datetime(2026, 3, 1, tzinfo=UTC)
    db.commit()
    later = import_files(db, storage, user, [("b.pdf", esh_pdf(number=OTHER_NUMBER))])["b.pdf"]
    assert later.status == "available"  # 软预警不拦截
    assert later.extra["suspect_duplicate"] == [{"invoice_id": first.id, "issue_date": "2026-02-11"}]  # 导入时已打标记
    similar = client.get(f"{BASE}/{later.id}/similar", headers=headers_of(client, "zhang")).json()
    assert [item["id"] for item in similar["items"]] == [first.id]


def test_similar_hides_other_employees_from_employee_but_not_finance(client, db, storage):
    """QA-D2：普通员工看相似票只见本人名下，不暴露他人姓名/票号/备注/发票 ID；财务、管理员看全量。"""
    user = make_user(db, "zhang", name="张三")
    first = import_files(db, storage, user, [("a.pdf", esh_pdf())])["a.pdf"]
    first.status, first.reimbursed_at = "reimbursed", datetime(2026, 3, 1, tzinfo=UTC)
    other_user = make_user(db, "li", name="李四")
    others = import_files(db, storage, other_user, [("c.pdf", esh_pdf(number=THIRD_NUMBER))])["c.pdf"]
    others.status, others.reimbursed_at = "reimbursed", datetime(2026, 3, 1, tzinfo=UTC)
    others.remark = "李四的私密备注"
    db.commit()
    later = import_files(db, storage, user, [("b.pdf", esh_pdf(number=OTHER_NUMBER))])["b.pdf"]

    resp = client.get(f"{BASE}/{later.id}/similar", headers=headers_of(client, "zhang"))
    assert resp.status_code == 200
    similar = resp.json()
    assert [item["id"] for item in similar["items"]] == [first.id]
    assert similar["total"] == 1
    assert "李四" not in resp.text
    assert THIRD_NUMBER not in resp.text
    assert "李四的私密备注" not in resp.text

    make_user(db, "fin", role="finance")
    make_user(db, "boss", role="admin")
    for username in ("fin", "boss"):
        similar = client.get(f"{BASE}/{later.id}/similar", headers=headers_of(client, username)).json()
        assert {item["id"] for item in similar["items"]} == {first.id, others.id}
        assert similar["total"] == 2
