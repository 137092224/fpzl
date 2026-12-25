"""后台补充接口的结构：AI 通道、AI 用量、审计日志、统计、历史导入。

AI 通道的密钥只写不读：请求里有 api_key，响应里只有 api_key_last4（末四位），
明文和密文都不出现在任何响应里。
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

CAPABILITIES = ("vision", "text")


def _check_capability(cls, value: str | None) -> str | None:  # noqa: ARG001
    if value is not None and value not in CAPABILITIES:
        raise ValueError("capability 只能是 vision（视觉）或 text（文本）")
    return value


def _check_base_url(cls, value: str | None) -> str | None:  # noqa: ARG001
    if value is not None:
        value = value.strip().rstrip("/")
        if not value.startswith(("http://", "https://")):
            raise ValueError("base_url 要以 http:// 或 https:// 开头")
    return value


class AiModelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    provider: str = Field(min_length=1, max_length=32)
    model: str = Field(min_length=1, max_length=64)
    capability: str = "vision"
    base_url: str = Field(min_length=1, max_length=255)
    api_key: str = Field(min_length=1, max_length=512)  # 只写，加密入库
    is_primary: bool = False
    priority: int = Field(default=0, ge=-32768, le=32767)
    enabled: bool = True

    _capability = field_validator("capability")(_check_capability)
    _base_url = field_validator("base_url")(_check_base_url)


class AiModelUpdate(BaseModel):
    """PATCH：只改传了的字段。api_key 不传（或传空）表示密钥不变。"""

    name: str | None = Field(default=None, min_length=1, max_length=64)
    provider: str | None = Field(default=None, min_length=1, max_length=32)
    model: str | None = Field(default=None, min_length=1, max_length=64)
    capability: str | None = None
    base_url: str | None = Field(default=None, min_length=1, max_length=255)
    api_key: str | None = Field(default=None, max_length=512)
    is_primary: bool | None = None
    priority: int | None = Field(default=None, ge=-32768, le=32767)
    enabled: bool | None = None

    _capability = field_validator("capability")(_check_capability)
    _base_url = field_validator("base_url")(_check_base_url)


class AiModelPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    provider: str
    model: str
    capability: str
    base_url: str
    api_key_last4: str | None = None  # 解不开（没配主密钥等）时为 null
    is_primary: bool
    priority: int
    enabled: bool
    created_at: datetime
    updated_at: datetime


class AiModelTestResult(BaseModel):
    ok: bool
    latency_ms: int
    error: str | None = None
    model: str


class AiUsageItem(BaseModel):
    id: int
    user_id: int
    user_name: str | None = None
    model_config_id: int
    model_name: str | None = None  # 通道名称
    invoice_id: int | None = None
    purpose: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    ok: bool
    error: str | None = None
    created_at: datetime


class AiUsageSummary(BaseModel):
    """按筛选条件算的汇总，不分页。没有调用时各项为 0。"""

    total_calls: int
    total_input_tokens: int
    total_output_tokens: int
    avg_latency_ms: float
    failed_calls: int


class AiUsagePage(BaseModel):
    items: list[AiUsageItem]
    total: int
    summary: AiUsageSummary


class AuditLogItem(BaseModel):
    id: int
    actor_id: int
    actor_name: str | None = None
    action: str
    entity_type: str
    entity_id: int
    detail: dict = Field(default_factory=dict)
    ip: str | None = None
    created_at: datetime


class MonthlyImport(BaseModel):
    month: str  # 2026-12
    count: int


class AdminStats(BaseModel):
    invoice_status_counts: dict[str, int]
    pending_review: int
    held: int
    total_users: int
    storage_used_bytes: int
    storage_quota_bytes: int
    batch_status_counts: dict[str, int]
    monthly_imports: list[MonthlyImport]
    ai_calls_30d: int
    ai_failed_30d: int


class HistoryImportResult(BaseModel):
    """preview=true 时填 total/valid/invalid/rows/duplicates；
    preview=false 时填 total/imported/duplicates/invalid/errors。
    duplicates 两种情况都是重复的票号列表，duplicates_count 是它的长度。"""

    preview: bool
    total: int
    valid: int | None = None
    invalid: int
    imported: int | None = None
    duplicates: list[str]  # 重复的票号（库里已有或表内重复），预览和导入都给列表
    duplicates_count: int = 0
    rows: list[dict] = Field(default_factory=list)  # 预览的前 20 行
    errors: list[dict] = Field(default_factory=list)  # [{row, error}]


class UserOption(BaseModel):
    """按人筛选下拉用的最小用户简表（QA-E3）：财务和管理员可读，不暴露配额/用量/密码状态。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    name: str
    is_active: bool
