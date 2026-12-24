"""金额转换：票面写法转整数分、中文大写。"""

from decimal import Decimal

import pytest

from app.utils.money import normalize_rate, normalize_upper, to_cents, to_chinese_upper, to_decimal


@pytest.mark.parametrize(
    ("text", "cents"),
    [
        ("1061.39", 106139),
        ("1,061.39", 106139),
        ("¥13.01", 1301),
        ("￥ 27.31", 2731),
        ("－50.75", -5075),  # 全角负号的折扣行
        ("−3.05", -305),
        ("300.00", 30000),
        ("0", 0),
    ],
)
def test_to_cents(text, cents):
    assert to_cents(text) == cents


@pytest.mark.parametrize("text", [None, "", "   ", "***", "1.2.3", "1e5", "免税", "abc", "¥"])
def test_to_cents_rejects_non_amounts(text):
    assert to_cents(text) is None


def test_to_decimal():
    assert to_decimal("1") == Decimal("1")
    assert to_decimal("0.5") == Decimal("0.5")
    assert to_decimal("1,234.5000") == Decimal("1234.5000")
    assert to_decimal("***") is None
    assert to_decimal(None) is None


@pytest.mark.parametrize(
    ("text", "rate"),
    [
        ("6%", "6%"),
        ("0.06", "6%"),
        ("0.015", "1.5%"),
        ("0", "0%"),
        ("0.13", "13%"),
        ("免税", "免税"),
        ("不征税", "不征税"),
        (None, None),
        ("", None),
    ],
)
def test_normalize_rate(text, rate):
    assert normalize_rate(text) == rate


@pytest.mark.parametrize(
    ("cents", "upper"),
    [
        # 真实票据上见过的写法（圆、元两种都有，这里统一输出元）
        (112507, "壹仟壹佰贰拾伍元零柒分"),
        (2731, "贰拾柒元叁角壹分"),
        (9443, "玖拾肆元肆角叁分"),
        (1301, "壹拾叁元零壹分"),
        (30000, "叁佰元整"),
        (46420, "肆佰陆拾肆元贰角"),
        (10988, "壹佰零玖元捌角捌分"),
        # 零的用法。左边的数是“分”
        (100500, "壹仟零伍元整"),
        (1050000, "壹万零伍佰元整"),
        (10001000, "壹拾万零壹拾元整"),
        (10000000000, "壹亿元整"),
        (10050000000, "壹亿零伍拾万元整"),
        (10000000500, "壹亿零伍元整"),
        (100000001000, "壹拾亿零壹拾元整"),
        (100000100, "壹佰万零壹元整"),
        (100010001, "壹佰万零壹佰元零壹分"),
        # 整十、整百、整千都带“壹”
        (1000, "壹拾元整"),
        (10000, "壹佰元整"),
        (100000, "壹仟元整"),
        (1000000, "壹万元整"),
        (1000100, "壹万零壹元整"),
        (10000000, "壹拾万元整"),
        (100000000, "壹佰万元整"),
        (1000000000, "壹仟万元整"),
        # 角分
        (10001, "壹佰元零壹分"),
        (15, "壹角伍分"),
        (105, "壹元零伍分"),
        (150, "壹元伍角"),
        (5, "伍分"),
        (10, "壹角"),
        (0, "零元整"),
        (123456789, "壹佰贰拾叁万肆仟伍佰陆拾柒元捌角玖分"),
        (-1301, "负壹拾叁元零壹分"),
    ],
)
def test_to_chinese_upper(cents, upper):
    assert to_chinese_upper(cents) == upper


def test_normalize_upper():
    assert normalize_upper("壹仟壹佰贰拾伍圆零柒分") == "壹仟壹佰贰拾伍元零柒分"
    assert normalize_upper("人民币 叁佰元整") == "叁佰元"
    assert normalize_upper(None) == ""
