"""发票的业务判断，都是不碰数据库的纯函数：能不能用（R3）、指纹（R1）、分类（R16）、抬头（R11）。

参数统一是 schemas.invoice.InvoiceFields：解析结果、复核请求、入库记录都先转成它。
"""

from dataclasses import dataclass, field
from datetime import date

from app.parsing.common import uscc_valid
from app.schemas.invoice import InvoiceFields
from app.utils.money import normalize_upper, to_chinese_upper

NUMBER_LENGTHS = {20, 8}  # 数电票 20 位号码；旧式发票 8 位号码加 10 或 12 位发票代码
LEGACY_TAX_ID_LENGTHS = (15, 17, 20)  # 三证合一之前的税号没有统一的校验位算法
# 非增值税票据：火车票、行程单、定额票没有规范的销方税号/购买方税号，票号也不是 8/20 位
NON_VAT_TYPES = ("火车票", "行程单", "定额票")
OTHER_CATEGORY = "其他"


@dataclass
class CheckResult:
    problems: list[str] = field(default_factory=list)  # 有一条就不能转为可用
    warnings: list[str] = field(default_factory=list)  # 只是提示，不拦

    @property
    def ok(self) -> bool:
        return not self.problems


def check_invoice(fields: InvoiceFields, today: date | None = None) -> CheckResult:
    """R3：金额勾稽、税号校验位、票号位数、开票日期、购买方信息。任何一条不过都要人工复核。

    非增值税票据（火车票、行程单、定额票）放宽：不强制销方税号、购买方信息和 8/20 位
    票号，只要求票号或凭据号非空；开票日期、金额勾稽和明细合计校验照常，避免员工无法复核。
    """
    today = today or date.today()
    result = CheckResult()
    problems = result.problems
    non_vat = fields.invoice_type in NON_VAT_TYPES

    number = (fields.invoice_number or "").strip()
    if non_vat:
        if not number:
            problems.append("票号或凭据号缺失")
    elif not number.isdigit() or len(number) not in NUMBER_LENGTHS:
        problems.append("发票号码缺失或位数不对（数电票 20 位，旧式发票 8 位）")
    elif len(number) == 8 and not (fields.invoice_code or "").strip():
        problems.append("旧式发票缺少发票代码")

    if not (fields.seller_name or "").strip():
        problems.append("销售方名称缺失")
    # 非增值税票据不强制销方税号，也不校验其格式
    seller_tax_no = (fields.seller_tax_no or "").strip().upper()
    if not non_vat:
        if not seller_tax_no:
            problems.append("销售方税号缺失")
        elif len(seller_tax_no) == 18:
            if not uscc_valid(seller_tax_no):
                problems.append("销售方税号校验位不对")
        elif len(seller_tax_no) not in LEGACY_TAX_ID_LENGTHS or not seller_tax_no.isalnum():
            problems.append("销售方税号格式不对")

    if fields.issue_date is None:
        problems.append("开票日期缺失")
    elif fields.issue_date > today:
        problems.append("开票日期晚于今天")

    amount, tax, total = fields.amount_cents, fields.tax_cents, fields.total_cents
    if amount is None or tax is None or total is None:
        problems.append("票面金额不完整（合计金额、合计税额、价税合计）")
    else:
        if amount < 0 or tax < 0:
            problems.append("金额或税额是负数")
        if total != amount + tax:
            problems.append(f"金额加税额不等于价税合计（相差 {abs(total - amount - tax) / 100:.2f} 元）")
        if total <= 0:
            problems.append("价税合计必须大于零")

    if not fields.items:
        problems.append("没有明细行")
    else:
        item_amount, item_tax = sum(i.amount_cents for i in fields.items), sum(i.tax_cents for i in fields.items)
        if amount is not None and item_amount != amount:
            problems.append(f"明细行金额合计（{item_amount / 100:.2f} 元）与票面合计金额不一致")
        if tax is not None and item_tax != tax:
            problems.append(f"明细行税额合计（{item_tax / 100:.2f} 元）与票面合计税额不一致")

    if total is not None and fields.total_in_words:
        if normalize_upper(fields.total_in_words) != normalize_upper(to_chinese_upper(total)):
            problems.append("价税合计的大写和小写不一致")

    if not non_vat:
        buyer_name, buyer_tax_no = (fields.buyer_name or "").strip(), (fields.buyer_tax_no or "").strip()
        if not buyer_name and not buyer_tax_no:
            problems.append("购买方信息缺失")
        if len(buyer_tax_no) == 18 and not uscc_valid(buyer_tax_no.upper()):
            result.warnings.append("购买方税号不是有效的统一社会信用代码（购买方是个人的话属正常）")
    return result


def make_fingerprint(number: str | None, code: str | None, invoice_type: str | None = None) -> str | None:
    """R1 的防重依据。数电票：ELEC:号码；旧式票：VAT:代码:号码。
    非增值税票（火车票、行程单、定额票）没有 8/20 位数字票号，用 NONVAT:类型:票号做指纹，
    长度截到指纹列的 80 字符以内。号码读不出、或者旧式票缺发票代码时返回 None，
    调用方改用文件哈希（IMG:哈希）。"""
    number = (number or "").strip()
    code = (code or "").strip()
    if invoice_type in NON_VAT_TYPES and number:
        fingerprint = f"NONVAT:{invoice_type}:{number}"
        return fingerprint if len(fingerprint) <= 80 else fingerprint[:80]
    if not number.isdigit():
        return None
    if code:
        return f"VAT:{code}:{number}"
    return f"ELEC:{number}" if len(number) == 20 else None


def categorize(items, category_rules: dict) -> tuple[str | None, str | None]:
    """R16：先按税收分类简称（可以再限定名称关键词）查映射表，查不到用项目名称里的关键词。
    几行明细分类不一样时，以金额最大的那一行为准；折扣行不参与。返回（分类, 来源），都没命中返回 (None, None)。"""
    by_tax = category_rules.get("by_tax_category", [])
    by_keyword = category_rules.get("by_keyword", [])
    best: tuple[int, str, str] | None = None
    for item in items:
        if item.amount_cents <= 0:
            continue
        tax_category = (item.tax_category or "").strip()
        category = next(
            (
                rule["category"]
                for rule in by_tax
                if rule.get("tax_category") == tax_category and rule.get("name_contains", "") in item.name
            ),
            None,
        )
        source = "tax_class"
        if category is None:
            category = next((rule["category"] for rule in by_keyword if rule["keyword"] in item.name), None)
            source = "keyword"
        if category and (best is None or item.amount_cents > best[0]):
            best = (item.amount_cents, category, source)
    return (best[1], best[2]) if best else (None, None)


def judge_buyer(fields: InvoiceFields, user_name: str | None, company: dict) -> str:
    """R11：购买方是公司或员工本人的票通过，其余是“其他抬头”。返回 company、self、other、unknown。

    公司抬头（settings_rules 的 company.info）没配置时分不出“公司”和“其他”，记 unknown、不拦截。
    """
    tax_no = (fields.buyer_tax_no or "").strip().upper()
    company_nos = {n.strip().upper() for n in [company.get("tax_no"), *(company.get("legacy_tax_nos") or [])] if n}
    company_name = (company.get("name") or "").strip()
    name = (fields.buyer_name or "").strip()
    if company_nos and tax_no in company_nos:
        return "company"
    if company_name and name == company_name:
        return "company"
    if name and user_name and name == user_name.strip():
        return "self"
    if not name and not tax_no:
        return "unknown"
    return "other" if company_nos or company_name else "unknown"
