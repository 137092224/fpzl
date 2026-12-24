"""解析模块的单元测试。票据是程序合成的假票，不依赖真实样本。

真实票据的回归在 test_parsing_samples.py。
"""

import io
import zipfile
from datetime import date
from decimal import Decimal

import pymupdf
import pytest

from app.parsing import NotAnInvoice, UnreadableInvoice, parse_invoice
from app.parsing.common import detect_kind, find_tax_id, kind_for_extension, parse_date, uscc_valid
from tests import factories
from tests.factories import BUYER, BUYER_ID, MM, NUMBER, SELLER, SELLER_ID, einvoice_xml, esh_pdf, make_pdf


def test_uscc():
    assert uscc_valid(SELLER_ID) and uscc_valid(BUYER_ID)
    assert len(SELLER_ID) == 18
    assert not uscc_valid(SELLER_ID[:17] + ("0" if SELLER_ID[17] != "0" else "1"))  # 校验位不对
    assert not uscc_valid(SELLER_ID[:15])  # 旧式 15 位税号没有校验位，不按国标算
    assert not uscc_valid(SELLER_ID[:17] + "I")  # I 不在字符表里


def test_find_tax_id_prefers_valid_code_after_label():
    assert find_tax_id(f"名称：某公司 统一社会信用代码/纳税人识别号：{SELLER_ID}") == SELLER_ID
    assert find_tax_id(f"纳税人识别号：{SELLER_ID}12345678") == SELLER_ID  # 后面粘着密码区的数字
    assert find_tax_id(f"地址：XX路 电话：0000-00000000 {BUYER_ID}") == BUYER_ID
    assert find_tax_id("没有任何税号的文字") is None


def test_parse_date():
    assert parse_date("2026年08月30日") == date(2026, 8, 30)
    assert parse_date("开票日期：2026-02-11") == date(2026, 2, 11)
    assert parse_date("2026-08-30 12:00:00") == date(2026, 8, 30)
    assert parse_date("2026年13月01日") is None
    assert parse_date(None) is None


def test_kind_for_extension():
    assert kind_for_extension("a.PDF") == "pdf"
    assert kind_for_extension("发票.xml") == "xml"
    assert kind_for_extension("photo.jpeg") == "image"
    assert kind_for_extension("all.zip") == "zip"
    assert kind_for_extension("noext") is None
    assert kind_for_extension("x.exe") is None


def test_detect_kind():
    assert detect_kind(b"%PDF-1.7\n...") == "pdf"
    assert detect_kind(b"\x89PNG\r\n\x1a\n") == "image"
    assert detect_kind(b"\xff\xd8\xff\xe0") == "image"
    assert detect_kind(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image"
    assert detect_kind(b'<?xml version="1.0"?><EInvoice><A/></EInvoice>') == "xml"
    assert detect_kind(b"\xef\xbb\xbf  <ns:EInvoice/>") == "xml"
    assert detect_kind(b"<html><body/></html>") == "xml-other"
    assert detect_kind(b"PK\x03\x04garbage") == "zip"  # 坏的压缩包：按 zip 处理，解压时会报错
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("OFD.xml", "<ofd/>")
    assert detect_kind(buffer.getvalue()) == "ofd"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a.pdf", b"%PDF-")
    assert detect_kind(buffer.getvalue()) == "zip"
    assert detect_kind(b"MZ\x90\x00") == "unknown"


def test_content_that_cannot_be_read_needs_manual_entry():
    with pytest.raises(UnreadableInvoice) as caught:  # 认不出内容的文件也进池人工填，不直接丢掉
        parse_invoice(b"MZ\x90\x00 not an invoice")
    assert caught.value.layout_type == "unknown"


def test_zip_is_expanded_before_parsing():
    with pytest.raises(NotAnInvoice):
        parse_invoice(b"PK\x03\x04" + b"\0" * 40)


def test_synthetic_esh_pdf():
    invoice = parse_invoice(esh_pdf())
    assert invoice.layout_type == "esh_pdf"
    assert invoice.invoice_type == "数电票普票"
    assert invoice.invoice_number == NUMBER
    assert invoice.invoice_code is None
    assert (invoice.seller_name, invoice.seller_tax_no) == (SELLER, SELLER_ID)
    assert (invoice.buyer_name, invoice.buyer_tax_no) == (BUYER, BUYER_ID)
    assert invoice.issue_date == date(2026, 2, 11)
    assert (invoice.amount_cents, invoice.tax_cents, invoice.total_cents) == (2651, 80, 2731)
    assert invoice.total_in_words == "贰拾柒圆叁角壹分"
    assert not invoice.is_red
    assert len(invoice.items) == 1
    item = invoice.items[0]
    assert (item.tax_category, item.name, item.tax_rate, item.amount_cents, item.tax_cents, item.total_cents) == (
        "运输服务",
        "客运服务费",
        "3%",
        2651,
        80,
        2731,
    )
    assert (invoice.page_count, invoice.page_width_mm, invoice.page_height_mm) == (1, 210.0, 140.0)


def test_red_esh_pdf_is_flagged():
    """P1-3：PDF 红字发票——合计金额/税额/价税合计的负号（-、－、−）都要认出来，触发 is_red。"""
    invoice = parse_invoice(esh_pdf(amount="-26.51", tax="-0.80", total="-27.31", upper="负贰拾柒圆叁角壹分"))
    assert invoice.is_red
    assert (invoice.amount_cents, invoice.tax_cents, invoice.total_cents) == (-2651, -80, -2731)
    fullwidth = parse_invoice(esh_pdf(amount="－26.51", tax="－0.80", total="－27.31", upper="负贰拾柒圆叁角壹分"))
    assert fullwidth.is_red and fullwidth.total_cents == -2731


def test_minus_sign_u2212_is_read_as_negative():
    """P1-3：数学减号 −（U+2212）也要认作负号。合成票用的字体打不出这个字形，
    所以直接对 extract_fields 喂按行归并好的词，验证正则本身。"""
    from app.parsing.pdf_text import extract_fields
    from app.utils.money import to_cents

    rows = [
        (165.0, [(20, 40, 165.0, "合计"), (250, 290, 165.0, "¥−26.51"), (300, 340, 165.0, "¥−0.80")]),
        (
            180.0,
            [
                (20, 200, 180.0, "价税合计（大写）负贰拾柒圆叁角壹分"),
                (200, 260, 180.0, "（小写）¥−27.31"),
            ],
        ),
    ]
    fields = extract_fields(rows, 396.85)
    # 税额前的 ¥ 被合计正则的分隔位吃掉，组里不带 ¥
    assert fields["合计金额"] == "¥−26.51" and fields["合计税额"] == "−0.80"
    assert fields["价税合计(小写)"] == "¥−27.31"
    assert (to_cents(fields["合计金额"]), to_cents(fields["价税合计(小写)"])) == (-2651, -2731)


def test_tax_free_esh_pdf_treats_star_tax_as_zero():
    """P1-3：免税/不征税发票税额栏是 "***"，税额按 0 分处理，金额和价税合计照常读。"""
    from app.services.importer import _fields_of

    invoice = parse_invoice(esh_pdf(amount="26.51", tax="***", total="26.51", upper="贰拾陆圆伍角壹分"))
    assert (invoice.amount_cents, invoice.tax_cents, invoice.total_cents) == (2651, 0, 2651)
    assert not invoice.is_red
    assert invoice.items[0].tax_cents == 0  # 明细行税额 "***" 同样按 0 分处理
    assert _fields_of(invoice)[1].ok is True  # 金额勾稽和明细合计都对得上，可以直接复核


def _custom_esh_pdf(*, amount_line, tax_line, total_line, amount="26.51", tax="***", upper="贰拾陆圆伍角壹分"):
    """和 factories.esh_pdf 同一版式，只改合计行和价税合计（小写）的写法。"""
    lines = [
        (20, 30, "电子发票（普通发票）"),
        (20, 45, "购买方"),
        (280, 45, "销售方"),
        (20, 60, "名称：张三"),
        (280, 60, f"名称：{SELLER}"),
        (20, 75, "统一社会信用代码/纳税人识别号：" + BUYER_ID),
        (280, 75, "统一社会信用代码/纳税人识别号：" + SELLER_ID),
        (20, 100, "开票日期：2026年02月11日"),
        (20, 115, f"发票号码：{NUMBER}"),
        (20, 135, "项目名称"),
        (200, 135, "税率"),
        (250, 135, "税额"),
        (300, 135, "金额"),
        (20, 150, "*运输服务*客运服务费"),
        (200, 150, "3%"),
        (250, 150, tax),
        (300, 150, amount),
        (20, 165, "合计"),
        (250, 165, amount_line),
        (300, 165, tax_line),
        (20, 180, f"价税合计（大写）{upper} （小写）{total_line}"),
        (20, 195, "收款人：某甲  开票人：某乙"),
    ]
    return make_pdf(lines)


def test_tax_free_total_without_yen_before_stars():
    """P1：免税票合计行税额 "***" 前面没有 ¥ 也要认出来，税额按 0 分处理。"""
    from app.services.importer import _fields_of

    invoice = parse_invoice(_custom_esh_pdf(amount_line="¥26.51", tax_line="***", total_line="¥26.51"))
    assert (invoice.amount_cents, invoice.tax_cents, invoice.total_cents) == (2651, 0, 2651)
    assert not invoice.is_red
    assert invoice.items[0].tax_cents == 0
    assert _fields_of(invoice)[1].ok is True


def test_red_total_with_minus_before_yen():
    """P1：红字票负号写在 ¥ 前面（-¥26.51）也要认出来，触发 is_red。"""
    invoice = parse_invoice(
        _custom_esh_pdf(
            amount_line="-¥26.51",
            tax_line="-¥0.80",
            total_line="-¥27.31",
            amount="-26.51",
            tax="-0.80",
            upper="负贰拾柒圆叁角壹分",
        )
    )
    assert invoice.is_red
    assert (invoice.amount_cents, invoice.tax_cents, invoice.total_cents) == (-2651, -80, -2731)


def test_same_invoice_with_different_bytes_still_gives_the_same_number():
    first, second = parse_invoice(esh_pdf()), parse_invoice(esh_pdf(remark="第二次下载"))
    assert first.invoice_number == second.invoice_number == NUMBER


def test_personal_buyer():
    invoice = parse_invoice(esh_pdf(buyer="张三", buyer_id=""))
    assert (invoice.buyer_name, invoice.buyer_tax_no) == ("张三", None)


def test_pdf_without_text_layer_needs_manual_entry():
    doc = pymupdf.open()
    page = doc.new_page(width=210 * MM, height=140 * MM)
    page.draw_rect(pymupdf.Rect(20, 20, 200, 100))
    data = doc.tobytes()
    doc.close()
    with pytest.raises(UnreadableInvoice) as caught:
        parse_invoice(data)
    assert caught.value.layout_type == "image"


def test_pdf_with_unknown_layout_needs_manual_entry():
    with pytest.raises(UnreadableInvoice) as caught:
        parse_invoice(make_pdf([(20, 30, "这是一份很长的普通文件，不是任何一种认识的票据版式，需要人工处理。")]))
    assert caught.value.layout_type == "unknown"


def test_broken_pdf_is_unreadable():
    with pytest.raises(UnreadableInvoice):
        parse_invoice(b"%PDF-1.7\nbroken")


def test_synthetic_xml_with_discount_line():
    invoice = parse_invoice(einvoice_xml())
    assert invoice.layout_type == "esh_xml"
    assert invoice.invoice_type == "数电票专票"
    assert invoice.invoice_number == NUMBER
    assert (invoice.seller_name, invoice.seller_tax_no) == (SELLER, SELLER_ID)
    assert (invoice.buyer_name, invoice.buyer_tax_no) == (BUYER, BUYER_ID)
    assert invoice.issue_date == date(2026, 8, 30)
    assert (invoice.amount_cents, invoice.tax_cents, invoice.total_cents) == (43793, 2627, 46420)
    assert not invoice.is_red
    first, discount = invoice.items
    assert (first.tax_category, first.name, first.tax_rate) == ("生产生活服务", "餐费", "6%")
    assert (first.quantity, first.unit_price) == (Decimal("1"), Decimal("488.68"))
    assert first.tax_code == "3070401000000000000"
    assert (first.amount_cents, first.tax_cents, first.total_cents) == (48868, 2932, 51800)
    assert (discount.amount_cents, discount.tax_cents, discount.total_cents) == (-5075, -305, -5380)


def test_red_xml_is_flagged():
    assert parse_invoice(einvoice_xml(red=True)).is_red


def test_xml_entities_are_not_resolved():
    # 外部实体不能被解析：不加载 DTD、不读本地文件。实体引用保持原样，读出来是空
    hostile = (
        b'<?xml version="1.0"?><!DOCTYPE EInvoice [<!ENTITY xxe SYSTEM "file:///C:/Windows/win.ini">]>'
        b"<EInvoice><EInvoiceData><SellerInformation><SellerName>&xxe;</SellerName></SellerInformation>"
        b"</EInvoiceData></EInvoice>"
    )
    invoice = parse_invoice(hostile)
    assert invoice.seller_name is None


def test_xml_that_is_not_an_einvoice_needs_manual_entry():
    with pytest.raises(UnreadableInvoice):
        parse_invoice(b"<Other><A>1</A></Other>")


def test_factory_zip_is_a_zip():
    assert detect_kind(factories.zip_of({"a.xml": einvoice_xml()})) == "zip"
