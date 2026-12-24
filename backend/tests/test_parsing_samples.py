"""用 本地样本/发票 里的真实票据做回归。样本目录不在版本库里，没有样本时整组跳过。

期望值只写版面、票种、日期、金额、明细这些内容，不含公司名、税号、人名（开发约定：期望结果要脱敏）。
改 app/parsing 下的任何代码后都要跑这一组。
"""

import io
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import func, select
from starlette.datastructures import UploadFile

from app.models import ImportItem, Invoice, InvoiceFile
from app.parsing import parse_invoice
from app.parsing.common import uscc_valid
from app.services import rules
from app.services.uploads import ingest
from app.utils.money import normalize_upper, to_chinese_upper
from app.worker import loop as worker
from tests.conftest import make_user

SAMPLES = Path(__file__).resolve().parents[2] / "本地样本" / "发票"
# 目录编号（01、02……）到样本文件的对应
FILES = (
    {int(path.parent.name): path for path in SAMPLES.glob("[0-9][0-9]/*") if path.is_file()} if SAMPLES.is_dir() else {}
)

# 目录编号: (版面, 票种, 号码位数, 有发票代码, 开票日期, 合计金额, 合计税额, 价税合计, 明细行)
# 明细行: (税收分类简称, 名称, 税率, 金额, 税额)，金额单位是分
EXPECTED = {
    1: (
        "esh_pdf",
        "数电票专票",
        20,
        False,
        "2026-07-03",
        106139,
        6368,
        112507,
        [("生产生活服务", "云服务费", "6%", 106139, 6368)],
    ),
    2: ("esh_pdf", "数电票普票", 20, False, "2026-02-11", 2651, 80, 2731, [("运输服务", "客运服务费", "3%", 2651, 80)]),
    3: (
        "esh_pdf",
        "数电票普票",
        20,
        False,
        "2026-02-11",
        9168,
        275,
        9443,
        [("运输服务", "客运服务费", "3%", 9168, 275)],
    ),
    4: (
        "esh_pdf",
        "数电票普票",
        20,
        False,
        "2026-07-03",
        1263,
        38,
        1301,
        [("交通运输服务", "客运服务费", "3%", 1263, 38)],
    ),
    5: (
        "esh_pdf",
        "数电票普票",
        20,
        False,
        "2026-02-09",
        28302,
        1698,
        30000,
        [("信息系统增值服务", "微信", "6%", 28302, 1698)],
    ),
    6: (
        "esh_pdf",
        "数电票普票",
        20,
        False,
        "2026-08-30",
        43793,
        2627,
        46420,
        [("生产生活服务", "餐费", "6%", 48868, 2932), ("生产生活服务", "餐费", "6%", -5075, -305)],
    ),
    8: (
        "esh_xml",
        "数电票普票",
        20,
        False,
        "2026-08-30",
        43793,
        2627,
        46420,
        [("生产生活服务", "餐费", "6%", 48868, 2932), ("生产生活服务", "餐费", "6%", -5075, -305)],
    ),
    9: ("vat_pdf", "增值税电子普通发票", 8, True, "2025-05-27", 361, 33, 394, [("经营租赁", "通行费", "9%", 361, 33)]),
    10: ("vat_pdf", "增值税电子普通发票", 8, True, "2025-05-27", 970, 29, 999, [("经营租赁", "通行费", "3%", 970, 29)]),
    11: (
        "esh_pdf",
        "数电票普票",
        20,
        False,
        "2025-12-30",
        10668,
        320,
        10988,
        [("运输服务", "客运服务费", "3%", 10668, 320)],
    ),
}


@pytest.mark.parametrize("index", sorted(EXPECTED))
def test_real_sample(index):
    if index not in FILES:
        pytest.skip("没有这个样本")
    invoice = parse_invoice(FILES[index].read_bytes())
    layout, kind, number_len, has_code, day, amount, tax, total, items = EXPECTED[index]

    assert (invoice.layout_type, invoice.invoice_type) == (layout, kind)
    assert invoice.invoice_number is not None and len(invoice.invoice_number) == number_len
    assert invoice.invoice_number.isdigit()
    assert (invoice.invoice_code is not None) is has_code
    assert invoice.issue_date == date.fromisoformat(day)
    assert (invoice.amount_cents, invoice.tax_cents, invoice.total_cents) == (amount, tax, total)
    assert [(i.tax_category, i.name, i.tax_rate, i.amount_cents, i.tax_cents) for i in invoice.items] == items
    assert not invoice.is_red

    # 购销方都读到了，税号通过国标校验位
    assert invoice.seller_name and invoice.buyer_name
    assert uscc_valid(invoice.seller_tax_no) and uscc_valid(invoice.buyer_tax_no)

    # 勾稽（R3）：明细加起来等于合计，金额加税额等于价税合计，大写和小写一致
    assert sum(i.amount_cents for i in invoice.items) == amount
    assert sum(i.tax_cents for i in invoice.items) == tax
    assert amount + tax == total
    assert normalize_upper(invoice.total_in_words) == normalize_upper(to_chinese_upper(total))


def test_same_invoice_in_pdf_and_xml():
    """06 是 PDF、08 是 XML，同一张发票的两个文件。同票号合并（R19）和跨格式查重都靠号码一致。"""
    if not {6, 8} <= set(FILES):
        pytest.skip("没有这对样本")
    pdf, xml = parse_invoice(FILES[6].read_bytes()), parse_invoice(FILES[8].read_bytes())
    assert (pdf.layout_type, xml.layout_type) == ("esh_pdf", "esh_xml")
    assert pdf.invoice_number == xml.invoice_number
    assert (pdf.total_cents, pdf.seller_tax_no, pdf.buyer_tax_no) == (
        xml.total_cents,
        xml.seller_tax_no,
        xml.buyer_tax_no,
    )


def test_legacy_toll_invoice_extras():
    """旧式通行费票：有校验码、车牌号、通行日期，上下排列的购销方也能读出来。"""
    if 9 not in FILES:
        pytest.skip("没有这个样本")
    invoice = parse_invoice(FILES[9].read_bytes())
    assert invoice.invoice_code and len(invoice.invoice_code) in (10, 12)
    assert len(invoice.extra["校验码"].replace(" ", "")) == 20
    assert {"车牌号", "通行日期起", "通行日期止"} <= set(invoice.extra)
    assert (invoice.page_width_mm, invoice.page_height_mm) == (215.2, 139.0)


def test_all_samples_go_through_the_whole_import_pipeline(db, storage):
    """把全部样本一次性导入：走完上传、查重、解析、校验、分类、合并、落库。在测试库里跑，不留下任何数据。"""
    if not FILES:
        pytest.skip("没有样本")
    user = make_user(db, "zhang", name="张三")
    rules.seed(db, user.id)
    files = [(path.name, path.read_bytes()) for _, path in sorted(FILES.items())]
    task = ingest(db, user, storage, [UploadFile(file=io.BytesIO(data), filename=name) for name, data in files])
    assert (task.status, task.total_count) == ("queued", len(FILES))

    worker.run_once(db, storage)

    db.refresh(task)
    assert (task.status, task.done_count) == ("done", len(FILES))
    items = db.scalars(select(ImportItem).where(ImportItem.task_id == task.id).order_by(ImportItem.id)).all()
    # 每个文件都有结果，没有一个失败：真实票据必须全部自动入池，不用人工复核
    assert all(item.result == "ok" for item in items), [(i.file_name, i.result, i.message) for i in items]
    invoices = db.scalars(select(Invoice)).all()
    # 06 和 08 是同一张票的 PDF 和 XML，合并成一条
    assert len(invoices) == len(FILES) - 1
    assert all(invoice.status == "available" for invoice in invoices)
    assert all(invoice.extra["review_problems"] == [] for invoice in invoices)
    categories = sorted(invoice.category for invoice in invoices)
    # 交通：2、3、4、7、11（客运）加 9、10（通行费）；餐饮：6+8 合并的那张；其余没有命中规则，归“其他”
    assert categories == sorted(["交通"] * 7 + ["餐饮"] + ["其他"] * 2)
    merged = next(invoice for invoice in invoices if len(invoice.files) == 2)
    assert (merged.layout_type, merged.category, merged.total_cents) == ("esh_xml", "餐饮", 46420)
    assert sorted(f.kind for f in merged.files) == ["pdf", "xml"]
    assert db.scalar(select(func.count()).select_from(InvoiceFile)) == len(FILES)  # 原件一个不少地存下来了
    db.refresh(user)
    assert user.storage_used_bytes == sum(len(data) for _, data in files)
