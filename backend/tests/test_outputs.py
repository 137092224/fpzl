"""三件套输出接口：合并 PDF 拼版、明细表 xlsx 公式、生成历史、套打校准值。"""

import hashlib
import io
import itertools
from datetime import date

import pymupdf
import pytest
from openpyxl import load_workbook

from app.models import Invoice, InvoiceFile
from app.outputs import merged as merged_output
from tests.conftest import bearer, login, make_user
from tests.factories import esh_pdf

PASSWORD = "password123"
_counter = itertools.count(1)
MM = 72 / 25.4


def headers_of(client, username: str) -> dict:
    return bearer(login(client, username, PASSWORD))


def make_invoice(db, user, category="交通", total=21100, issue=date(2026, 9, 14), seller="测试乙有限公司"):
    number = f"26{next(_counter):018d}"
    invoice = Invoice(
        user_id=user.id,
        status="available",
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


def attach_file(db, storage, user, invoice, kind: str, data: bytes):
    folder = storage.root / "files" / f"u{user.id}"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{invoice.id}-{kind}.{'pdf' if kind == 'pdf' else 'bin'}"
    (folder / name).write_bytes(data)
    file_row = InvoiceFile(
        invoice_id=invoice.id,
        user_id=user.id,
        kind=kind,
        file_path=f"u{user.id}/{name}",
        file_size_bytes=len(data),
        file_sha256=hashlib.sha256(data + str(invoice.id).encode()).hexdigest(),
    )
    db.add(file_row)
    db.commit()
    return file_row


def make_batch(client, headers, invoice_ids, **extra):
    body = {"source_mode": "A", "title": "差旅报销", "voucher_type": "simaa", "invoice_ids": invoice_ids}
    body.update(extra)
    resp = client.post("/api/v1/batches", headers=headers, json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def png_bytes() -> bytes:
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 120))
    pixmap.clear_with(200)
    return pixmap.tobytes("png")


def test_merged_pdf_2up_pages_size_tags_and_placeholder(client, db, storage):
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    first = make_invoice(db, zhang, "交通", 21100)
    attach_file(db, storage, zhang, first, "pdf", esh_pdf(number=first.invoice_number))
    second = make_invoice(db, zhang, "餐饮", 15000, seller="饭店")
    attach_file(db, storage, zhang, second, "pdf", esh_pdf(number=second.invoice_number))
    xml_only = make_invoice(db, zhang, "住宿", 14000, seller="酒店")
    attach_file(db, storage, zhang, xml_only, "xml", b"<xml/>")
    batch = make_batch(client, headers, [first.id, second.id, xml_only.id])
    resp = client.post(
        f"/api/v1/batches/{batch['id']}/outputs/merged-pdf",
        headers=headers,
        json={"layout": "2up", "tags": True},
    )
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/pdf"
    doc = pymupdf.open(stream=resp.content, filetype="pdf")
    assert len(doc) == 2  # 3 张票一页两张
    for page in doc:
        assert abs(page.rect.width - 210 * MM) < 1
        assert abs(page.rect.height - 297 * MM) < 1
    text = "".join(page.get_text() for page in doc)
    # 角标：序号 分类 金额（和票面文字重叠时提取顺序会乱，用 search_for 找）
    assert any(page.search_for("¥211.00") for page in doc)
    assert "3 住宿 ¥140.00" in text
    assert "无可打印文件" in text  # 只有 XML 的票是占位页
    assert xml_only.invoice_number in text and "酒店" in text


def test_merged_pdf_1up_original_size_and_image_invoice(client, db, storage):
    zhang = make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    pdf_invoice = make_invoice(db, zhang, "交通", 21100)
    attach_file(db, storage, zhang, pdf_invoice, "pdf", esh_pdf(number=pdf_invoice.invoice_number))
    image_invoice = make_invoice(db, zhang, "餐饮", 8800, seller="饭店")
    attach_file(db, storage, zhang, image_invoice, "image", png_bytes())
    batch = make_batch(client, headers, [pdf_invoice.id, image_invoice.id])
    resp = client.post(
        f"/api/v1/batches/{batch['id']}/outputs/merged-pdf", headers=headers, json={"layout": "1up", "tags": False}
    )
    assert resp.status_code == 200, resp.text
    doc = pymupdf.open(stream=resp.content, filetype="pdf")
    assert len(doc) == 2
    # 第一页是票面原尺寸（假票 210×140mm），图片票放 A4 页
    assert abs(doc[0].rect.height - 140 * MM) < 2
    assert abs(doc[1].rect.width - 210 * MM) < 1
    assert abs(doc[1].rect.height - 297 * MM) < 1
    assert doc[1].get_images()


def test_merged_pdf_without_invoices_is_400(client, db):
    make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    batch = make_batch(
        client,
        headers,
        [],
        allowances=[
            {"kind": "meal", "start_date": "2026-09-14", "end_date": "2026-09-14", "days": 1, "rate_cents": 6000}
        ],
    )
    resp = client.post(f"/api/v1/batches/{batch['id']}/outputs/merged-pdf", headers=headers, json={})
    assert resp.status_code == 400


def test_detail_xlsx_headers_formulas_and_signatures(client, db, storage):
    zhang = make_user(db, "zhang", name="张三")
    headers = headers_of(client, "zhang")
    transport = make_invoice(db, zhang, "交通", 21100)
    meal = make_invoice(db, zhang, "餐饮", 15050, seller="饭店")
    batch = make_batch(
        client,
        headers,
        [transport.id, meal.id],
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
    )
    resp = client.post(f"/api/v1/batches/{batch['id']}/outputs/detail-xlsx", headers=headers, json={})
    assert resp.status_code == 200, resp.text
    sheet = load_workbook(io.BytesIO(resp.content)).active
    assert sheet["A1"].value == "报销明细表"
    assert batch["batch_no"] in sheet["A2"].value and "张三" in sheet["A2"].value
    # 双层表头
    assert sheet["A3"].value == "序号"
    assert sheet["D3"].value == "费用明细"
    assert [sheet.cell(row=4, column=col).value for col in range(4, 9)] == ["餐饮", "住宿", "加油", "交通", "其他"]
    assert sheet["I3"].value == "小计" and sheet["J3"].value == "备注"
    # 数据行：两张发票加一条补贴，金额按元两位小数
    projects = [sheet.cell(row=row, column=3).value for row in range(5, 8)]
    assert "饭店" in projects and any("差旅补贴" in str(item) for item in projects)
    amounts = {(row, col): sheet.cell(row=row, column=col).value for row in range(5, 8) for col in range(4, 9)}
    assert 211.0 in amounts.values() and 150.5 in amounts.values() and 200.0 in amounts.values()
    # 小计和合计是公式
    for row in range(5, 8):
        assert sheet.cell(row=row, column=9).value == f"=SUM(D{row}:H{row})"
    total_row = 8
    assert sheet.cell(row=total_row, column=1).value == "合计"
    for col in range(4, 10):
        letter = sheet.cell(row=total_row, column=col).coordinate[0]
        assert sheet.cell(row=total_row, column=col).value == f"=SUM({letter}5:{letter}7)"
    signatures = " ".join(str(sheet.cell(row=total_row + 2, column=col).value or "") for col in range(1, 11))
    for label in ("报销人", "部门负责人", "财务审核", "出纳"):
        assert label in signatures


def test_detail_xlsx_b2_uses_rows(client, db):
    make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    resp = client.post(
        "/api/v1/batches",
        headers=headers,
        json={
            "source_mode": "B2",
            "title": "B2",
            "voucher_type": "kingdee",
            "rows": [
                {
                    "row_no": 1,
                    "expense_date": "2026-09-14",
                    "project": "杭州评审",
                    "meal_cents": 15000,
                    "transport_cents": 21100,
                }
            ],
        },
    )
    batch = resp.json()
    resp = client.post(f"/api/v1/batches/{batch['id']}/outputs/detail-xlsx", headers=headers, json={})
    sheet = load_workbook(io.BytesIO(resp.content)).active
    assert sheet["C5"].value == "杭州评审"
    assert sheet["D5"].value == 150.0 and sheet["G5"].value == 211.0


def test_outputs_history_and_permissions(client, db, storage):
    zhang, _li = make_user(db, "zhang"), make_user(db, "li")
    make_user(db, "fin", role="finance")
    headers = headers_of(client, "zhang")
    invoice = make_invoice(db, zhang)
    attach_file(db, storage, zhang, invoice, "pdf", esh_pdf(number=invoice.invoice_number))
    batch = make_batch(client, headers, [invoice.id])
    url = f"/api/v1/batches/{batch['id']}/outputs"
    assert client.post(f"{url}/merged-pdf", headers=headers_of(client, "li"), json={}).status_code == 403
    assert client.post(f"{url}/merged-pdf", headers=headers, json={}).status_code == 200
    assert client.post(f"{url}/detail-xlsx", headers=headers_of(client, "fin"), json={}).status_code == 200
    history = client.get(url, headers=headers).json()
    assert history["total"] == 2
    assert {item["kind"] for item in history["items"]} == {"merged_pdf", "detail_xlsx"}
    assert all(len(item["file_sha256"]) == 64 for item in history["items"])


def test_print_offsets_save_and_upsert(client, db):
    make_user(db, "zhang")
    headers = headers_of(client, "zhang")
    assert client.get("/api/v1/print-offsets", headers=headers).json() == {"items": [], "total": 0}
    saved = client.put(
        "/api/v1/print-offsets",
        headers=headers,
        json={"voucher_type": "simaa", "printer_name": "HP 1020", "offset_x_mm": 1.5, "offset_y_mm": -2.0},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["offset_x_mm"] == 1.5 and saved.json()["offset_y_mm"] == -2.0
    updated = client.put(
        "/api/v1/print-offsets",
        headers=headers,
        json={"voucher_type": "simaa", "printer_name": "HP 1020", "offset_x_mm": 2.0, "offset_y_mm": 0.5},
    )
    assert updated.json()["id"] == saved.json()["id"]  # 同一打印机是更新不是新增
    listed = client.get("/api/v1/print-offsets?voucher_type=simaa", headers=headers).json()
    assert listed["total"] == 1 and listed["items"][0]["offset_x_mm"] == 2.0
    assert client.get("/api/v1/print-offsets?voucher_type=kingdee", headers=headers).json()["total"] == 0


def _merged_entry(path, number: str, invoice_id: int) -> dict:
    return {
        "invoice_id": invoice_id,
        "file_kind": "pdf",
        "file_path": path,
        "invoice_number": number,
        "seller_name": "测试乙有限公司",
        "category": "交通",
        "total_cents": 21100,
        "issue_date": date(2026, 9, 14),
    }


def _write_pdf(path, text: str = "invoice") -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=210 * MM, height=140 * MM)
    page.insert_text((20, 40), text, fontsize=12)
    doc.save(path)
    doc.close()


def test_merged_pdf_corrupt_pdf_becomes_placeholder(tmp_path):
    good = tmp_path / "good.pdf"
    _write_pdf(good)
    corrupt = tmp_path / "corrupt.pdf"
    corrupt.write_bytes(b"this is not a pdf at all" * 16)
    entries = [_merged_entry(good, "GOOD-1", 1), _merged_entry(corrupt, "BAD-2", 2)]
    data = merged_output.build_merged_pdf(entries, layout="2up", tags=False)
    doc = pymupdf.open(stream=data, filetype="pdf")
    assert len(doc) == 1  # 好票一格 + 损坏票占位一格，不崩也不缺页
    text = "".join(page.get_text() for page in doc)
    assert "PDF 文件无法读取" in text
    assert "BAD-2" in text


def test_merged_pdf_closes_all_docs_on_success(tmp_path, monkeypatch):
    first, second = tmp_path / "a.pdf", tmp_path / "b.pdf"
    _write_pdf(first, "a")
    _write_pdf(second, "b")
    opened = []
    real_open = pymupdf.open

    def tracking_open(*args, **kwargs):
        doc = real_open(*args, **kwargs)
        opened.append(doc)
        return doc

    monkeypatch.setattr(merged_output.pymupdf, "open", tracking_open)
    data = merged_output.build_merged_pdf(
        [_merged_entry(first, "A-1", 1), _merged_entry(second, "B-2", 2)], layout="2up", tags=True
    )
    assert data.startswith(b"%PDF")
    assert len(opened) == 3  # 两张源票 + 输出文档
    assert all(doc.is_closed for doc in opened)


def test_merged_pdf_closes_all_docs_on_draw_error(tmp_path, monkeypatch):
    first, second = tmp_path / "a.pdf", tmp_path / "b.pdf"
    _write_pdf(first, "a")
    _write_pdf(second, "b")
    opened = []
    real_open = pymupdf.open

    def tracking_open(*args, **kwargs):
        doc = real_open(*args, **kwargs)
        opened.append(doc)
        return doc

    def boom(*args, **kwargs):
        raise RuntimeError("draw failed")

    monkeypatch.setattr(merged_output.pymupdf, "open", tracking_open)
    monkeypatch.setattr(merged_output, "_draw_in_slot", boom)
    with pytest.raises(RuntimeError, match="draw failed"):
        merged_output.build_merged_pdf(
            [_merged_entry(first, "A-1", 1), _merged_entry(second, "B-2", 2)], layout="2up", tags=False
        )
    assert len(opened) == 3  # 两张源票 + 输出文档，异常时也全部关闭
    assert all(doc.is_closed for doc in opened)
