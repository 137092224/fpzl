"""解析结果的数据结构。

解析只负责“读出票面写了什么”，不判断这张票能不能用；能不能用由 services/invoice_checks 判断。
金额是整数分，读不出的字段是 None。
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass
class ParsedItem:
    name: str
    tax_category: str | None = None  # 票面项目名称里星号中间的税收分类简称，如“运输服务”
    tax_code: str | None = None
    spec: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    tax_rate: str | None = None
    amount_cents: int | None = None  # 折扣行是负数
    tax_cents: int | None = None
    total_cents: int | None = None
    extra: dict = field(default_factory=dict)  # 单位、车牌号、通行日期这类列


@dataclass
class ParsedInvoice:
    layout_type: str  # esh_pdf、vat_pdf、esh_xml
    invoice_type: str | None = None  # 数电票普票、数电票专票、增值税电子普通发票……
    invoice_number: str | None = None
    invoice_code: str | None = None
    seller_name: str | None = None
    seller_tax_no: str | None = None
    buyer_name: str | None = None
    buyer_tax_no: str | None = None
    issue_date: date | None = None
    amount_cents: int | None = None  # 票面的合计金额
    tax_cents: int | None = None  # 票面的合计税额
    total_cents: int | None = None  # 票面印的价税合计（小写）
    total_in_words: str | None = None
    is_red: bool = False
    items: list[ParsedItem] = field(default_factory=list)
    extra: dict = field(default_factory=dict)  # 票种特有：校验码、车牌号、通行日期起止、类型
    page_count: int | None = None
    page_width_mm: float | None = None
    page_height_mm: float | None = None
