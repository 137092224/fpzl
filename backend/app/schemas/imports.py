"""导入任务的请求和响应结构。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ImportItemPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    file_name: str
    result: str  # ok、review、duplicate_file、duplicate_invoice、red_invoice、held_title、quota_exceeded、parse_failed
    invoice_id: int | None
    message: str | None
    created_at: datetime


class ImportTaskPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str  # queued、running、done、failed、cancelled
    source: str
    total_count: int
    done_count: int
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    counts: dict[str, int] = {}  # 各种结果的文件数
