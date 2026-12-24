"""能不能用（R3）、指纹（R1）、分类（R16）、抬头（R11）。都是纯函数。"""

from datetime import date

import pytest

from app.schemas.invoice import InvoiceFields, InvoiceItemFields
from app.services import rules
from app.services.invoice_checks import OTHER_CATEGORY, categorize, check_invoice, judge_buyer, make_fingerprint
from tests.factories import BUYER, BUYER_ID, NUMBER, SELLER, SELLER_ID

TODAY = date(2026, 12, 23)
COMPANY = {"name": BUYER, "tax_no": BUYER_ID, "legacy_tax_nos": []}


def item(amount=2651, tax=80, name="客运服务费", tax_category="运输服务") -> InvoiceItemFields:
    return InvoiceItemFields(name=name, tax_category=tax_category, tax_rate="3%", amount_cents=amount, tax_cents=tax)


def valid_fields(**overrides) -> InvoiceFields:
    data = dict(
        invoice_type="数电票普票",
        invoice_number=NUMBER,
        seller_name=SELLER,
        seller_tax_no=SELLER_ID,
        buyer_name=BUYER,
        buyer_tax_no=BUYER_ID,
        issue_date=date(2026, 2, 11),
        amount_cents=2651,
        tax_cents=80,
        total_cents=2731,
        total_in_words="贰拾柒圆叁角壹分",
        items=[item()],
    )
    data.update(overrides)
    return InvoiceFields(**data)


def test_valid_invoice_passes():
    result = check_invoice(valid_fields(), TODAY)
    assert result.ok
    assert result.problems == []


@pytest.mark.parametrize(
    ("overrides", "problem"),
    [
        ({"invoice_number": None}, "发票号码缺失或位数不对"),
        ({"invoice_number": "123456789"}, "发票号码缺失或位数不对"),
        ({"invoice_number": "12345678"}, "旧式发票缺少发票代码"),
        ({"seller_name": " "}, "销售方名称缺失"),
        ({"seller_tax_no": None}, "销售方税号缺失"),
        ({"seller_tax_no": SELLER_ID[:17] + ("0" if SELLER_ID[17] != "0" else "1")}, "销售方税号校验位不对"),
        ({"seller_tax_no": "12345"}, "销售方税号格式不对"),
        ({"issue_date": None}, "开票日期缺失"),
        ({"issue_date": date(2026, 12, 24)}, "开票日期晚于今天"),
        ({"total_cents": 2732}, "金额加税额不等于价税合计"),
        ({"total_cents": None}, "票面金额不完整"),
        ({"items": []}, "没有明细行"),
        ({"items": [item(amount=2600)]}, "明细行金额合计"),
        ({"items": [item(tax=79)]}, "明细行税额合计"),
        ({"total_in_words": "贰拾柒圆叁角贰分"}, "价税合计的大写和小写不一致"),
        ({"buyer_name": None, "buyer_tax_no": None}, "购买方信息缺失"),
    ],
)
def test_each_rule_blocks(overrides, problem):
    result = check_invoice(valid_fields(**overrides), TODAY)
    assert not result.ok
    assert problem in " ".join(result.problems)


def test_legacy_invoice_with_15_digit_tax_id_and_code():
    legacy = valid_fields(
        invoice_number="16112233",
        invoice_code="3100231130",
        seller_tax_no="913100001234567",
        total_in_words="贰拾柒圆叁角壹分",
    )
    assert check_invoice(legacy, TODAY).ok
    assert make_fingerprint(legacy.invoice_number, legacy.invoice_code) == "VAT:3100231130:16112233"


def test_discount_lines_are_fine():
    fields = valid_fields(
        items=[item(amount=3226, tax=193), item(amount=-575, tax=-113)],
        amount_cents=2651,
        tax_cents=80,
    )
    assert check_invoice(fields, TODAY).ok


def test_personal_buyer_id_only_warns():
    fields = valid_fields(buyer_name="张三", buyer_tax_no="110101199001011234")  # 身份证号，不是统一社会信用代码
    result = check_invoice(fields, TODAY)
    assert result.ok
    assert result.warnings


def test_non_vat_ticket_relaxes_tax_id_buyer_and_number_rules():
    """P2-3：火车票/行程单/定额票放宽销方税号、购买方与 8/20 位票号的强制要求。"""
    train = valid_fields(
        invoice_type="火车票",
        invoice_number="E123456789",  # 非 8/20 位的凭据号
        seller_tax_no=None,
        buyer_name=None,
        buyer_tax_no=None,
    )
    assert check_invoice(train, TODAY).ok
    itinerary = valid_fields(
        invoice_type="行程单",
        invoice_number="123456",  # 6 位也不拦
        seller_tax_no="12345",  # 格式不对也不拦
        buyer_name=None,
        buyer_tax_no=None,
    )
    assert check_invoice(itinerary, TODAY).ok
    quota = valid_fields(
        invoice_type="定额票",
        invoice_number="D20260211001",
        seller_tax_no=None,
        buyer_name=None,
        buyer_tax_no=None,
    )
    assert check_invoice(quota, TODAY).ok


def test_non_vat_ticket_still_requires_number_date_and_amounts():
    """P2-3：放宽之后仍保留非空票号或凭据号、开票日期、金额勾稽和明细合计校验。"""
    no_number = valid_fields(
        invoice_type="火车票", invoice_number=None, seller_tax_no=None, buyer_name=None, buyer_tax_no=None
    )
    assert "票号或凭据号缺失" in check_invoice(no_number, TODAY).problems
    assert (
        "开票日期缺失"
        in check_invoice(
            valid_fields(
                invoice_type="行程单", issue_date=None, seller_tax_no=None, buyer_name=None, buyer_tax_no=None
            ),
            TODAY,
        ).problems
    )
    wrong_total = valid_fields(
        invoice_type="定额票", total_cents=9999, seller_tax_no=None, buyer_name=None, buyer_tax_no=None
    )
    assert "金额加税额不等于价税合计" in " ".join(check_invoice(wrong_total, TODAY).problems)
    assert "明细行金额合计" in " ".join(
        check_invoice(
            valid_fields(
                invoice_type="火车票",
                items=[item(amount=2600)],
                seller_tax_no=None,
                buyer_name=None,
                buyer_tax_no=None,
            ),
            TODAY,
        ).problems
    )


def test_zero_total_is_a_problem():
    zero = valid_fields(amount_cents=0, tax_cents=0, total_cents=0, total_in_words=None, items=[])
    assert "价税合计必须大于零" in check_invoice(zero, TODAY).problems


def test_fingerprint():
    assert make_fingerprint(NUMBER, None) == f"ELEC:{NUMBER}"
    assert make_fingerprint(NUMBER, "3100231130") == f"VAT:3100231130:{NUMBER}"
    assert make_fingerprint("16112233", "3100231130") == "VAT:3100231130:16112233"
    assert make_fingerprint("16112233", None) is None  # 旧式票没有发票代码，分不出是哪一张
    assert make_fingerprint(None, None) is None
    assert make_fingerprint("abc", None) is None


def test_categorize():
    mapping = rules.DEFAULT_RULES["category.map"][0]
    meal = item(amount=100, name="餐费", tax_category="生产生活服务")
    assert categorize([meal], mapping) == ("餐饮", "tax_class")  # 简称加名称关键词
    assert categorize([item()], mapping) == ("交通", "tax_class")  # 只看简称
    assert categorize([item(tax_category=None, name="出租车费")], mapping) == ("交通", "keyword")  # 关键词兜底
    assert categorize([item(tax_category="信息系统增值服务", name="云服务费")], mapping) == (None, None)
    assert categorize([], mapping) == (None, None)
    assert OTHER_CATEGORY == "其他"


def test_categorize_follows_the_biggest_line_and_ignores_discounts():
    mapping = rules.DEFAULT_RULES["category.map"][0]
    lines = [
        item(amount=1000, name="餐费", tax_category="生产生活服务"),
        item(amount=-9000, tax=-540, name="餐费", tax_category="生产生活服务"),  # 折扣行不决定分类
        item(amount=8000, tax=240, name="住宿费", tax_category="住宿服务"),
    ]
    assert categorize(lines, mapping) == ("住宿", "tax_class")
    only_meal = [item(amount=1000, name="餐费", tax_category="生产生活服务"), item(amount=-300, tax=-18)]
    assert categorize(only_meal, mapping) == ("餐饮", "tax_class")


def test_judge_buyer():
    assert judge_buyer(valid_fields(), "张三", COMPANY) == "company"  # 税号是公司的
    assert judge_buyer(valid_fields(buyer_tax_no="91310000555555555X"), "张三", COMPANY) == "company"  # 名称是公司的
    personal = valid_fields(buyer_name="张三", buyer_tax_no=None)
    assert judge_buyer(personal, "张三", COMPANY) == "self"
    assert judge_buyer(valid_fields(buyer_name="李四", buyer_tax_no=None), "张三", COMPANY) == "other"
    assert judge_buyer(valid_fields(buyer_name=None, buyer_tax_no=None), "张三", COMPANY) == "unknown"
    # 公司抬头没配置：分不出“公司”和“其他”，一律记 unknown，不拦截
    assert judge_buyer(valid_fields(), "张三", {"name": "", "tax_no": ""}) == "unknown"
    assert judge_buyer(personal, "张三", {"name": "", "tax_no": ""}) == "self"


def test_judge_buyer_accepts_legacy_tax_numbers():
    company = {**COMPANY, "tax_no": "91310000999999999X", "legacy_tax_nos": [BUYER_ID]}
    assert judge_buyer(valid_fields(), "张三", company) == "company"
