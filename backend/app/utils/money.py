"""金额。票据上的金额一律先转成整数分再参与计算，不用浮点数（R14）。"""

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

DIGITS = "零壹贰叁肆伍陆柒捌玖"
UNITS = ("", "拾", "佰", "仟")
GROUPS = ("", "万", "亿", "兆")

_NUMBER = re.compile(r"[+-]?\d+(?:\.\d+)?")


def to_cents(text: str | None) -> int | None:
    """把票面上的金额写法转成整数分："1,061.39"、"¥13.01"、"－50.75"。不是金额（如 "***"）返回 None。"""
    cleaned = _clean(text)
    if cleaned is None or not _NUMBER.fullmatch(cleaned):
        return None
    try:
        value = Decimal(cleaned) * 100
    except InvalidOperation:
        return None
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


def to_decimal(text: str | None) -> Decimal | None:
    """数量、单价这类不是金额的数。读不出返回 None。"""
    cleaned = _clean(text)
    if cleaned is None or not _NUMBER.fullmatch(cleaned):
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def normalize_rate(text: str | None) -> str | None:
    """税率统一成票面的写法："6%"、"1.5%"、"免税"、"不征税"。XML 里写的是小数 0.06。"""
    if text is None:
        return None
    text = text.strip()
    if not text:
        return None
    if text.endswith("%"):
        return text[:16]
    value = to_decimal(text)
    if value is None:
        return text[:16]
    return f"{(value * 100).normalize():f}" + "%"


def _clean(text: str | None) -> str | None:
    if text is None:
        return None
    cleaned = text.strip()
    for old, new in ((",", ""), ("¥", ""), ("￥", ""), (" ", ""), ("－", "-"), ("−", "-")):
        cleaned = cleaned.replace(old, new)
    return cleaned or None


def to_chinese_upper(cents: int) -> str:
    """整数分转中文大写金额，写法和税局票面一致：
    “壹仟壹佰贰拾伍元零柒分”、“肆佰陆拾肆元贰角”、“叁佰元整”。分角都为零才加“整”，零角且分不为零时补“零”。"""
    if cents == 0:
        return "零元整"
    sign = "负" if cents < 0 else ""
    yuan, rest = divmod(abs(cents), 100)
    jiao, fen = divmod(rest, 10)
    parts = []
    if yuan:
        parts.append(_integer_to_upper(yuan) + "元")
    if jiao:
        parts.append(DIGITS[jiao] + "角")
    if fen:
        if yuan and not jiao:
            parts.append("零")
        parts.append(DIGITS[fen] + "分")
    if not rest:
        parts.append("整")
    return sign + "".join(parts)


def normalize_upper(text: str | None) -> str:
    """比较大写金额时用：去掉“人民币”、“整”和空格，“圆”统一成“元”。票面上圆、元两种写法都有。"""
    if not text:
        return ""
    for old, new in (("人民币", ""), ("整", ""), (" ", ""), ("圆", "元")):
        text = text.replace(old, new)
    return text.strip()


def _integer_to_upper(number: int) -> str:
    """整数部分。每四位一组，从高到低读；中间连续的零只读一个，末尾的零不读。"""
    digits = str(number)
    groups = []
    while digits:
        groups.append(digits[-4:])
        digits = digits[:-4]
    out = []
    zero_pending = False
    for index in range(len(groups) - 1, -1, -1):
        group = groups[index]
        for position, char in enumerate(group):
            if char == "0":
                zero_pending = True
                continue
            if zero_pending:
                out.append("零")
                zero_pending = False
            out.append(DIGITS[int(char)] + UNITS[len(group) - 1 - position])
        if index and any(char != "0" for char in group):
            out.append(GROUPS[index])
    return "".join(out)
