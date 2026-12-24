"""发票的请求和响应结构。

InvoiceFields 是一张发票票面内容的唯一结构：解析结果、复核请求、入库记录都转成它，
校验（R3）、分类（R16）、抬头判定（R11）只认这一个结构。
"""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.invoice import CATEGORIES


class InvoiceItemFields(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str = Field(min_length=1, max_length=128)
    tax_category: str | None = Field(default=None, max_length=64)
    tax_code: str | None = Field(default=None, max_length=32)
    spec: str | None = Field(default=None, max_length=64)
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    tax_rate: str | None = Field(default=None, max_length=16)
    amount_cents: int  # 折扣行是负数
    tax_cents: int
    extra: dict = Field(default_factory=dict)


class InvoiceFields(BaseModel):
    """票面内容。读不出、还没填的字段是 None。"""

    model_config = ConfigDict(from_attributes=True)

    invoice_type: str | None = Field(default=None, max_length=32)
    invoice_number: str | None = Field(default=None, max_length=32)
    invoice_code: str | None = Field(default=None, max_length=12)
    seller_name: str | None = Field(default=None, max_length=128)
    seller_tax_no: str | None = Field(default=None, max_length=20)
    buyer_name: str | None = Field(default=None, max_length=128)
    buyer_tax_no: str | None = Field(default=None, max_length=20)
    issue_date: date | None = None
    amount_cents: int | None = None
    tax_cents: int | None = None
    total_cents: int | None = None  # 票面印的价税合计（小写）
    total_in_words: str | None = Field(default=None, max_length=64)
    items: list[InvoiceItemFields] = Field(default_factory=list)
    extra: dict = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _drop_blank_strings(cls, value):
        """表单里留空的字符串当成没填，而不是存一个空串。"""
        if isinstance(value, dict):
            return {k: (None if isinstance(v, str) and not v.strip() else v) for k, v in value.items()}
        return value


class InvoiceItemPublic(InvoiceItemFields):
    id: int
    line_no: int
    total_cents: int


class InvoiceFilePublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    file_size_bytes: int
    page_count: int | None
    page_width_mm: float | None
    page_height_mm: float | None
    created_at: datetime


class InvoiceSummary(BaseModel):
    """列表里的一行。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str
    layout_type: str
    invoice_type: str | None
    invoice_number: str | None
    invoice_code: str | None
    seller_name: str | None
    issue_date: date | None
    amount_cents: int | None
    tax_cents: int | None
    total_cents: int | None
    buyer_name: str | None
    buyer_kind: str
    category: str | None
    category_source: str | None
    remark: str | None
    user_id: int
    user_name: str | None = None  # 报销人姓名
    suspect_duplicate: bool = False  # 有销方和金额相同、日期相近的已报销票（只提示，不拦截）
    locked_by_batch_id: int | None
    locked_batch_no: str | None = None  # 所属批次号，列表里显示“已被 BX-… 占用”用
    red_flushed_at: datetime | None
    created_at: datetime
    file_kinds: list[str] = Field(default_factory=list)


class InvoiceStatusCounts(BaseModel):
    """发票池页面顶部的数字：各种状态各有多少张。"""

    pending_review: int
    available: int
    draft_locked: int
    submitted_locked: int
    reimbursed: int
    held: int


class InvoiceDetail(InvoiceSummary):
    seller_tax_no: str | None
    buyer_tax_no: str | None
    total_in_words: str | None
    parse_method: str
    reviewed_by: int | None
    reviewed_at: datetime | None
    extra: dict
    items: list[InvoiceItemPublic]
    files: list[InvoiceFilePublic]
    reviewer_name: str | None = None


class InvoiceUpdate(BaseModel):
    category: str | None = Field(default=None, max_length=8)
    remark: str | None = Field(default=None, max_length=255)
    buyer_kind: str | None = Field(default=None, max_length=12)  # 只有财务和管理员能改，用来放行抬头异常的票

    @model_validator(mode="after")
    def _check_values(self):
        if self.category is not None and self.category not in CATEGORIES:
            raise ValueError("分类只能是 " + "、".join(CATEGORIES))
        if self.buyer_kind is not None and self.buyer_kind not in ("company", "self"):
            raise ValueError("抬头类型只能改成 company（公司）或 self（本人）")
        if self.category is None and self.remark is None and self.buyer_kind is None:
            raise ValueError("没有要修改的内容")
        return self


class ReviewRequest(BaseModel):
    """复核：交回更正后的全部票面内容。"""

    fields: InvoiceFields
    category: str | None = Field(default=None, max_length=8)  # 不填则按规则自动分类

    @model_validator(mode="after")
    def _check_category(self):
        if self.category is not None and self.category not in CATEGORIES:
            raise ValueError("分类只能是 " + "、".join(CATEGORIES))
        return self


__all__ = [
    "CATEGORIES",
    "InvoiceDetail",
    "InvoiceFields",
    "InvoiceFilePublic",
    "InvoiceItemFields",
    "InvoiceItemPublic",
    "InvoiceStatusCounts",
    "InvoiceSummary",
    "InvoiceUpdate",
    "ReviewRequest",
]
