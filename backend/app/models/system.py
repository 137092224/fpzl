"""规则配置、AI 通道与用量、导入任务、审计日志。对应 03-数据模型.md。"""

from datetime import datetime

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at_col, updated_at_col


class SettingRule(Base):
    __tablename__ = "settings_rules"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB)
    description: Mapped[str] = mapped_column(String(255))
    updated_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = updated_at_col()


class AiModelConfig(Base):
    __tablename__ = "ai_model_configs"
    __table_args__ = (CheckConstraint("capability IN ('vision', 'text')"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    capability: Mapped[str] = mapped_column(String(16))
    base_url: Mapped[str] = mapped_column(String(255))
    api_key_enc: Mapped[str] = mapped_column(Text)
    api_key_nonce: Mapped[str] = mapped_column(CHAR(24))
    is_primary: Mapped[bool] = mapped_column(Boolean, server_default=text("FALSE"))
    priority: Mapped[int] = mapped_column(SmallInteger, server_default=text("0"))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("TRUE"))
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()


class AiUsageLog(Base):
    __tablename__ = "ai_usage_logs"
    __table_args__ = (CheckConstraint("purpose IN ('extract', 'classify')"), Index("ix_ai_usage_created", "created_at"))

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    model_config_id: Mapped[int] = mapped_column(ForeignKey("ai_model_configs.id"))
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoices.id"))
    purpose: Mapped[str] = mapped_column(String(16))
    input_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    output_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    latency_ms: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    ok: Mapped[bool] = mapped_column(Boolean)
    error: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[datetime] = created_at_col()


class ImportTask(Base):
    __tablename__ = "import_tasks"
    __table_args__ = (
        CheckConstraint("source IN ('upload', 'link')"),
        CheckConstraint("status IN ('queued', 'running', 'done', 'failed', 'cancelled')"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    source: Mapped[str] = mapped_column(String(16), server_default=text("'upload'"))
    status: Mapped[str] = mapped_column(String(16))
    total_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    done_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))  # 被 worker 认领过几次，超过上限不再重试
    # 认领时写一次，之后每处理完一个文件更新一次。回收卡住的任务时只看它：太久没动才放回队列
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_col()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String(512))


IMPORT_RESULTS = (
    "ok",
    "review",
    "duplicate_file",
    "duplicate_invoice",
    "red_invoice",
    "held_title",
    "quota_exceeded",
    "parse_failed",
)


class ImportItem(Base):
    __tablename__ = "import_items"
    __table_args__ = (
        CheckConstraint(f"result IN ({', '.join(f"'{r}'" for r in IMPORT_RESULTS)})"),
        Index("ix_import_items_task", "task_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("import_tasks.id"))
    file_name: Mapped[str] = mapped_column(String(255))
    file_sha256: Mapped[str | None] = mapped_column(CHAR(64))
    result: Mapped[str] = mapped_column(String(24))
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoices.id"))
    message: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[datetime] = created_at_col()


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_entity", "entity_type", "entity_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[int] = mapped_column(BigInteger)
    detail: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    ip: Mapped[str | None] = mapped_column(INET)
    created_at: Mapped[datetime] = created_at_col()
