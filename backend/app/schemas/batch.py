"""报销批次的请求和响应结构。金额一律整数分，字段名以 _cents 结尾。"""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.invoice import InvoiceSummary

SOURCE_MODES = ("A", "B2")
VOUCHER_TYPES = ("simaa", "kingdee")
BATCH_STATUSES = ("draft", "submitted", "archived")
ALLOWANCE_KINDS = ("travel", "meal", "lodging_saving")


def _strip(value):
    return value.strip() if isinstance(value, str) else value


class AllowanceIn(BaseModel):
    """一条无票补贴。金额不由前端传，服务端按 days * rate_cents 算。"""

    kind: str
    start_date: date
    end_date: date
    place: str | None = Field(default=None, max_length=64)
    days: int = Field(gt=0, le=366)
    rate_cents: int = Field(ge=0)

    @field_validator("kind")
    @classmethod
    def _kind(cls, value: str) -> str:
        if value not in ALLOWANCE_KINDS:
            raise ValueError("补贴类型只能是 travel（差旅）、meal（餐补）、lodging_saving（住宿节约）")
        return value

    @field_validator("place")
    @classmethod
    def _place(cls, value):
        value = _strip(value)
        return value or None

    @model_validator(mode="after")
    def _dates(self):
        if self.end_date < self.start_date:
            raise ValueError("补贴结束日期不能早于开始日期")
        return self


class RowIn(BaseModel):
    """B2 明细表的一行。五类金额都是整数分，没填的按 0。"""

    row_no: int = Field(ge=1, le=9999)
    expense_date: date
    project: str = Field(min_length=1, max_length=64)
    meal_cents: int = Field(default=0, ge=0)
    lodging_cents: int = Field(default=0, ge=0)
    fuel_cents: int = Field(default=0, ge=0)
    transport_cents: int = Field(default=0, ge=0)
    other_cents: int = Field(default=0, ge=0)
    note: str | None = Field(default=None, max_length=255)

    @field_validator("project", "note")
    @classmethod
    def _text(cls, value):
        return _strip(value)


class TripIn(BaseModel):
    """差旅信息（金蝶差旅费报销单要用）。天数由服务端按起止日期算。"""

    start_date: date | None = None
    end_date: date | None = None
    route: str | None = Field(default=None, max_length=128)
    purpose: str | None = Field(default=None, max_length=255)

    @field_validator("route", "purpose")
    @classmethod
    def _text(cls, value):
        value = _strip(value)
        return value or None

    @model_validator(mode="after")
    def _dates(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("出差结束日期不能早于开始日期")
        return self


class BatchCreate(BaseModel):
    source_mode: str
    title: str = Field(min_length=1, max_length=128)
    voucher_type: str = "simaa"
    invoice_ids: list[int] = Field(default_factory=list)
    allowances: list[AllowanceIn] = Field(default_factory=list)
    rows: list[RowIn] = Field(default_factory=list)
    paste_text: str | None = None  # B2 也可以直接粘贴表格文本，格式同 PUT rows
    meal_rate_cents: int | None = Field(default=None, ge=0)
    meal_strategy: str | None = None
    trip: TripIn | None = None
    loan_cents: int = Field(default=0, ge=0)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("批次标题不能为空")
        return value

    @field_validator("source_mode")
    @classmethod
    def _mode(cls, value: str) -> str:
        if value not in SOURCE_MODES:
            raise ValueError("来源模式只能是 A 或 B2")
        return value

    @field_validator("voucher_type")
    @classmethod
    def _voucher(cls, value: str) -> str:
        if value not in VOUCHER_TYPES:
            raise ValueError("单据类型只能是 simaa（西玛）或 kingdee（金蝶）")
        return value

    @field_validator("meal_strategy")
    @classmethod
    def _strategy(cls, value):
        if value is not None and value not in ("A", "B"):
            raise ValueError("餐补超额策略只能是 A 或 B")
        return value


class BatchUpdate(BaseModel):
    """改草稿的基本信息。改餐补标准/策略只改快照，不自动重配，前端再调 match。"""

    title: str | None = Field(default=None, min_length=1, max_length=128)
    voucher_type: str | None = None
    loan_cents: int | None = Field(default=None, ge=0)
    meal_rate_cents: int | None = Field(default=None, ge=0)
    meal_strategy: str | None = None
    trip: TripIn | None = None

    @field_validator("title")
    @classmethod
    def _title(cls, value):
        if value is not None:
            value = value.strip()
            if not value:
                raise ValueError("批次标题不能为空")
        return value

    @field_validator("voucher_type")
    @classmethod
    def _voucher(cls, value):
        if value is not None and value not in VOUCHER_TYPES:
            raise ValueError("单据类型只能是 simaa（西玛）或 kingdee（金蝶）")
        return value

    @field_validator("meal_strategy")
    @classmethod
    def _strategy(cls, value):
        if value is not None and value not in ("A", "B"):
            raise ValueError("餐补超额策略只能是 A 或 B")
        return value


class InvoiceIdsIn(BaseModel):
    invoice_ids: list[int] = Field(default_factory=list)


class AllowancesIn(BaseModel):
    allowances: list[AllowanceIn] = Field(default_factory=list)


class RowsIn(BaseModel):
    rows: list[RowIn] = Field(default_factory=list)
    meal_rate_cents: int | None = Field(default=None, ge=0)
    meal_strategy: str | None = None
    paste_text: str | None = None

    @field_validator("meal_strategy")
    @classmethod
    def _strategy(cls, value):
        if value is not None and value not in ("A", "B"):
            raise ValueError("餐补超额策略只能是 A 或 B")
        return value


class SwapIn(BaseModel):
    invoice_ids: list[int] = Field(default_factory=list)


class UnvoucheredIn(BaseModel):
    unvouchered: bool


class ReasonIn(BaseModel):
    reason: str = Field(min_length=1, max_length=255)

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("必须填写原因")
        return value


# ---------------------------------------------------------------- 响应


class BatchSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    batch_no: str
    user_id: int
    user_name: str | None = None
    title: str
    source_mode: str
    voucher_type: str
    status: str
    invoice_total_cents: int
    allowance_total_cents: int
    unvouchered_total_cents: int
    grand_total_cents: int
    loan_cents: int
    meal_rate_cents: int | None
    meal_strategy: str | None
    trip_start_date: date | None
    trip_end_date: date | None
    trip_days: int | None
    trip_route: str | None
    trip_purpose: str | None
    submitted_at: datetime | None
    archived_at: datetime | None
    returned_at: datetime | None
    return_reason: str | None
    created_at: datetime
    updated_at: datetime
    invoice_count: int = 0
    missing_cents: int = 0


class BatchRowOut(BaseModel):
    id: int
    row_no: int
    expense_date: date
    project: str
    meal_cents: int
    lodging_cents: int
    fuel_cents: int
    transport_cents: int
    other_cents: int
    note: str | None
    subtotal_cents: int


class AllocationOut(BaseModel):
    invoice_id: int
    allocated_cents: int


class CellOut(BaseModel):
    id: int
    row_id: int
    row_no: int
    category: str
    amount_cents: int
    allowance_cents: int
    invoice_cents: int
    missing_cents: int
    unvouchered_cents: int
    match_method: str
    invoice_ids: list[int]
    allocations: list[AllocationOut]
    date_off: bool = False


class AllowanceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    start_date: date
    end_date: date
    place: str | None
    days: int
    rate_cents: int
    amount_cents: int


class BatchInvoiceOut(BaseModel):
    invoice_id: int
    allocated_cents: int
    cell_match_id: int | None
    invoice: InvoiceSummary


class BatchOutputOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    file_sha256: str
    params: dict
    generated_by: int
    generated_at: datetime


class BatchDetail(BatchSummary):
    rows: list[BatchRowOut] = Field(default_factory=list)
    cells: list[CellOut] = Field(default_factory=list)
    allowances: list[AllowanceOut] = Field(default_factory=list)
    invoices: list[BatchInvoiceOut] = Field(default_factory=list)
    outputs: list[BatchOutputOut] = Field(default_factory=list)
    category_totals: dict[str, int] = Field(default_factory=dict)
    failed_invoice_ids: list[int] = Field(default_factory=list)


class CandidateInvoice(InvoiceSummary):
    bound: bool = False  # 已经绑在这个格子上的票
    allocated_cents: int = 0  # 这张票分到这个格子的金额，没绑为 0


class CandidatesResult(BaseModel):
    items: list[CandidateInvoice]
    total: int


# ---------------------------------------------------------------- 输出与套打


class MergedPdfIn(BaseModel):
    layout: str = "2up"
    tags: bool = False

    @field_validator("layout")
    @classmethod
    def _layout(cls, value: str) -> str:
        if value not in ("2up", "1up"):
            raise ValueError("拼版方式只能是 2up（一页两张）或 1up（一页一张）")
        return value


class DetailXlsxIn(BaseModel):
    pass


class VoucherIn(BaseModel):
    voucher_type: str | None = None  # 不填用批次自己的单据类型
    mode: str = "blank"
    offset_x_mm: float = Field(default=0, ge=-50, le=50)
    offset_y_mm: float = Field(default=0, ge=-50, le=50)
    printer_name: str | None = Field(default=None, max_length=128)

    @field_validator("voucher_type")
    @classmethod
    def _voucher(cls, value):
        if value is not None and value not in VOUCHER_TYPES:
            raise ValueError("单据类型只能是 simaa（西玛）或 kingdee（金蝶）")
        return value

    @field_validator("mode")
    @classmethod
    def _mode(cls, value: str) -> str:
        if value not in ("blank", "overlay"):
            raise ValueError("套打模式只能是 blank（白纸）或 overlay（套打）")
        return value


class PrintOffsetIn(BaseModel):
    voucher_type: str
    printer_name: str = Field(default="", max_length=128)
    offset_x_mm: float = Field(ge=-50, le=50)
    offset_y_mm: float = Field(ge=-50, le=50)

    @field_validator("voucher_type")
    @classmethod
    def _voucher(cls, value: str) -> str:
        if value not in VOUCHER_TYPES:
            raise ValueError("单据类型只能是 simaa（西玛）或 kingdee（金蝶）")
        return value

    @field_validator("printer_name")
    @classmethod
    def _printer(cls, value):
        return _strip(value) or ""


class PrintOffsetOut(BaseModel):
    id: int
    voucher_type: str
    printer_name: str
    offset_x_mm: float
    offset_y_mm: float
    updated_at: datetime


class PrintOffsetsResult(BaseModel):
    items: list[PrintOffsetOut]
    total: int
