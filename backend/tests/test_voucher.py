"""套打单据：页面尺寸、分位入格、大写金额、偏移、车船/市内分列。"""

import itertools
from datetime import date
from pathlib import Path

import pymupdf
import pytest

from app.models import Invoice, InvoiceItem
from app.outputs.voucher import build_voucher_pdf, classify_transport, kingdee_rows, refund_str, split_amount_digits
from tests.conftest import bearer, login, make_user

PASSWORD = "password123"
_counter = itertools.count(1)
MM = 72 / 25.4


def headers_of(client, username: str) -> dict:
    return bearer(login(client, username, PASSWORD))


def make_invoice(db, user, category="交通", total=21100, item_name="客运服务费", invoice_type="数电票普票"):
    number = f"26{next(_counter):018d}"
    invoice = Invoice(
        user_id=user.id,
        status="available",
        parse_method="direct",
        layout_type="esh_pdf",
        invoice_type=invoice_type,
        invoice_number=number,
        fingerprint=f"ELEC:{number}",
        seller_name="测试乙有限公司",
        buyer_name="测试甲有限公司",
        buyer_kind="company",
        issue_date=date(2026, 9, 14),
        amount_cents=total,
        tax_cents=0,
        total_cents=total,
        category=category,
        category_source="manual",
        extra={},
    )
    db.add(invoice)
    db.flush()
    if item_name:
        db.add(
            InvoiceItem(
                invoice_id=invoice.id,
                line_no=1,
                name=item_name,
                amount_cents=total,
                tax_cents=0,
                total_cents=total,
                extra={},
            )
        )
    db.commit()
    return invoice


def sample_data(**overrides):
    data = {
        "user_name": "张三",
        "department": "测试部",
        "job_title": "工程师",
        "date_str": "2026-09-16",
        "trip_route": "成都—杭州",
        "trip_purpose": "方案评审",
        "trip_period": "2026-09-14~09-15 2天",
        "rows": [("餐饮", 15000), ("住宿", 14000), ("加油", 0), ("交通", 21100), ("其他", 20000)],
        "grand_total_cents": 70100,
        "loan_cents": 50000,
        "refund_cents": 20100,
        "invoice_count": 3,
    }
    data.update(overrides)
    return data


def page_of(data: bytes):
    doc = pymupdf.open(stream=data, filetype="pdf")
    assert len(doc) == 1
    return doc[0]


def test_split_amount_digits():
    assert split_amount_digits(0) == ["", "", "", "", "", "0", "0", "0"]
    assert split_amount_digits(50) == ["", "", "", "", "", "0", "5", "0"]
    assert split_amount_digits(105) == ["", "", "", "", "", "1", "0", "5"]
    assert split_amount_digits(21100) == ["", "", "", "2", "1", "1", "0", "0"]
    assert split_amount_digits(12345678) == ["1", "2", "3", "4", "5", "6", "7", "8"]
    # 100 万元以上分位格装不下，返回全空由调用方写完整金额
    assert split_amount_digits(100_000_000) == [""] * 8


def test_classify_transport_keywords():
    assert classify_transport(["火车票", "铁路客运"]) == "车船费"
    assert classify_transport(["数电票普票", "出租车费"]) == "市内交通费"
    assert classify_transport(["地铁乘车"]) == "市内交通费"
    assert classify_transport(["去火车站打车"]) == "市内交通费"  # 市内关键词优先
    # 网约车标准项目名、无品牌销方名：未命中长途词时按市内（4 级判定第 3 级）
    assert classify_transport(["运输服务", "客运服务费"]) == "市内交通费"
    assert classify_transport(["*运输服务*客运服务费"]) == "市内交通费"
    assert classify_transport(["某汽车服务有限公司", "*运输服务*客运服务"]) == "市内交通费"
    assert classify_transport(["运输服务"]) == "车船费"  # 什么都沾不上，兜底车船


def test_classify_transport_rideshare_brands_are_city():
    # 真实网约车品牌（销方/明细常见写法）归市内交通费
    for brand in ("T3出行", "享道出行", "曹操出行", "高德出行", "阳光出行", "首汽约车", "安安用车", "如祺出行"):
        assert classify_transport(["数电票普票", brand]) == "市内交通费", brand
    for brand in ("神州专车", "哈啰出行", "花小猪打车", "滴滴出行"):
        assert classify_transport([brand]) == "市内交通费", brand
    for text in ("网约车服务费", "专车服务费", "快车服务费", "顺风车服务费", "共享单车骑行费"):
        assert classify_transport([text]) == "市内交通费", text
    # 法定销方名不含品牌词时靠通用词命中
    for seller in (
        "南京领行科技股份有限公司",
        "某阳光汽车服务有限公司",
        "某某出行服务有限公司",
        "某某用车服务有限公司",
    ):
        assert classify_transport([seller, "*运输服务*客运服务费"]) == "市内交通费", seller


def test_classify_transport_long_distance_is_not_city():
    # 纯长途文本不能被扩充后的市内名单误判
    assert classify_transport(["火车票"]) == "车船费"
    assert classify_transport(["高铁票", "铁路客运服务"]) == "车船费"
    assert classify_transport(["机票", "航空运输服务"]) == "车船费"
    assert classify_transport(["长途客运服务费"]) == "车船费"
    assert classify_transport(["轮渡船票"]) == "车船费"
    # 子串陷阱：明确长途词必须先于“客运服务费”命中，不能被第 3 级抢走
    assert classify_transport(["公路客运服务费"]) == "车船费"
    assert classify_transport(["道路客运服务"]) == "车船费"
    assert classify_transport(["高速公路通行费"]) == "车船费"
    assert classify_transport(["水路客运服务费"]) == "车船费"


def test_kingdee_rows_balance_to_grand_total():
    rows = kingdee_rows(
        {"餐饮": 21000, "住宿": 14000, "加油": 30000, "交通": 26100, "其他": 20000},
        long_distance_cents=21100,
        city_cents=5000,
        meal_allowance_cents=12000,
        grand_total_cents=111100,
    )
    assert [label for label, _amount in rows] == ["车船费", "市内交通费", "住宿费", "伙食补助", "其他费用"]
    assert sum(amount for _label, amount in rows) == 111100
    assert dict(rows)["伙食补助"] == 12000


def test_simaa_blank_size_labels_and_upper_amount():
    page = page_of(build_voucher_pdf(sample_data(), "simaa", "blank"))
    assert abs(page.rect.width - 210 * MM) < 1
    assert abs(page.rect.height - 110 * MM) < 1
    text = page.get_text()
    assert "费 用 报 销 单" in text
    assert "报销人：" in text and "张三" in text
    assert "柒佰零壹元整" in text  # 701.00 元的大写
    assert "应补 ¥201.00" in text  # 报销 701 > 借款 500，公司补发员工
    assert "3 张" in text


def test_kingdee_blank_size_and_trip_fields():
    data = sample_data(
        rows=[("车船费", 21100), ("市内交通费", 5000), ("住宿费", 14000), ("伙食补助", 12000), ("其他费用", 0)]
    )
    page = page_of(build_voucher_pdf(data, "kingdee", "blank"))
    assert abs(page.rect.width - 240 * MM) < 1
    assert abs(page.rect.height - 120 * MM) < 1
    text = page.get_text()
    assert "差 旅 费 报 销 单" in text
    assert "出差人：" in text and "成都—杭州" in text and "方案评审" in text


def test_overlay_has_data_only_and_offset_shifts_it():
    plain = page_of(build_voucher_pdf(sample_data(), "simaa", "overlay", 0, 0))
    text = plain.get_text()
    assert "张三" in text
    assert "报销人" not in text and "费 用 报 销 单" not in text  # 套打只画数据
    shifted = page_of(build_voucher_pdf(sample_data(), "simaa", "overlay", 5, 3))
    plain_box = plain.search_for("张三")[0]
    shifted_box = shifted.search_for("张三")[0]
    assert abs((shifted_box.x0 - plain_box.x0) - 5 * MM) < 1
    assert abs((shifted_box.y0 - plain_box.y0) - 3 * MM) < 1


def test_refund_str_direction():
    # refund = 报销 - 借款（口径 C1）：正数应补、负数应退、零只打 ¥0.00
    assert refund_str(20100) == "应补 ¥201.00"
    assert refund_str(-9900) == "应退 ¥99.00"
    assert refund_str(0) == "¥0.00"


def test_refund_negative_means_pay_back():
    # 报销 < 借款：员工退还公司
    page = page_of(build_voucher_pdf(sample_data(refund_cents=-9900), "simaa", "blank"))
    assert "应退 ¥99.00" in page.get_text()


def test_kingdee_refund_positive_is_supplement():
    # 金蝶与西玛共用同一口径：报销 > 借款应补
    page = page_of(build_voucher_pdf(sample_data(), "kingdee", "blank"))
    assert "应补 ¥201.00" in page.get_text()


def test_refund_zero_for_both_voucher_types():
    # 报销 == 借款：西玛、金蝶都只打 ¥0.00，不带应退/应补字样
    data = sample_data(grand_total_cents=50000, loan_cents=50000, refund_cents=0)
    for voucher_type in ("simaa", "kingdee"):
        text = page_of(build_voucher_pdf(data, voucher_type, "blank")).get_text()
        assert "¥0.00" in text, voucher_type
        assert "应退 ¥" not in text and "应补 ¥" not in text, voucher_type


# 本机可能存在的真实中文字体（Windows / Linux 常见路径），有才测嵌入路径
_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simsun.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
)


def _available_font() -> Path | None:
    return next((Path(item) for item in _FONT_CANDIDATES if Path(item).is_file()), None)


def _embedded_font_exts(page) -> set[str]:
    # get_fonts() 每项 (xref, ext, type, basefont, name, encoding, ...)，ext 非空表示字体已嵌入
    return {font[1] for font in page.get_fonts() if font[1]}


def test_voucher_font_missing_path_falls_back(monkeypatch, tmp_path):
    # 配置指向不存在的文件：回退内置 china-s，照常生成（参数和环境变量两条路都测）
    missing = tmp_path / "no-such-font.ttf"
    page = page_of(build_voucher_pdf(sample_data(), "simaa", "blank", font_path=missing))
    assert "张三" in page.get_text()
    monkeypatch.setenv("ZPT_VOUCHER_FONT_PATH", str(missing))
    page = page_of(build_voucher_pdf(sample_data(), "simaa", "blank"))
    assert "张三" in page.get_text()


def test_voucher_font_embedded_when_configured(monkeypatch):
    font_path = _available_font()
    if font_path is None:
        pytest.skip("本机没有可用的中文字体文件，跳过嵌入字体测试")
    # 显式参数：字体被嵌入 PDF
    page = page_of(build_voucher_pdf(sample_data(), "simaa", "blank", font_path=font_path))
    assert _embedded_font_exts(page), page.get_fonts()
    # 环境变量配置同样生效
    monkeypatch.setenv("ZPT_VOUCHER_FONT_PATH", str(font_path))
    page = page_of(build_voucher_pdf(sample_data(), "kingdee", "blank"))
    assert _embedded_font_exts(page), page.get_fonts()


def test_voucher_api_kingdee_splits_transport(client, db):
    zhang = make_user(db, "zhang", name="张三")
    headers = headers_of(client, "zhang")
    train = make_invoice(db, zhang, "交通", 21100, item_name="铁路客运服务", invoice_type="火车票")
    taxi = make_invoice(db, zhang, "交通", 5000, item_name="出租车费")
    meal = make_invoice(db, zhang, "餐饮", 15000, item_name="餐费")
    resp = client.post(
        "/api/v1/batches",
        headers=headers,
        json={
            "source_mode": "A",
            "title": "差旅",
            "voucher_type": "kingdee",
            "invoice_ids": [train.id, taxi.id, meal.id],
            "allowances": [
                {"kind": "meal", "start_date": "2026-09-14", "end_date": "2026-09-15", "days": 2, "rate_cents": 6000}
            ],
            "trip": {"start_date": "2026-09-14", "end_date": "2026-09-15", "route": "成都—杭州", "purpose": "评审"},
            "loan_cents": 60000,
        },
    )
    batch = resp.json()
    assert batch["grand_total_cents"] == 21100 + 5000 + 15000 + 12000
    resp = client.post(
        f"/api/v1/batches/{batch['id']}/outputs/voucher",
        headers=headers,
        json={"voucher_type": "kingdee", "mode": "blank", "offset_x_mm": 0, "offset_y_mm": 0},
    )
    assert resp.status_code == 200, resp.text
    page = page_of(resp.content)
    assert abs(page.rect.width - 240 * MM) < 1
    text = page.get_text()
    assert "伍佰叁拾壹元整" in text  # 531.00
    assert "应退 ¥69.00" in text  # 报销 531 < 借款 600，员工退还公司
    assert "3 张" in text
    history = client.get(f"/api/v1/batches/{batch['id']}/outputs", headers=headers).json()
    assert history["items"][0]["kind"] == "voucher_pdf"
    assert history["items"][0]["params"]["voucher_type"] == "kingdee"
