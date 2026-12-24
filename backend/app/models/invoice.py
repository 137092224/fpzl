"""发票：主表、文件、明细行。对应 03-数据模型.md。"""

from datetime import date, datetime

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, created_at_col, updated_at_col
from app.models.user import User

INVOICE_STATUSES = ("pending_review", "available", "draft_locked", "submitted_locked", "reimbursed", "held")
CATEGORIES = ("餐饮", "住宿", "加油", "交通", "其他")
_QUOTED_CATEGORIES = ", ".join(f"'{c}'" for c in CATEGORIES)


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint(f"status IN ({', '.join(f"'{s}'" for s in INVOICE_STATUSES)})"),
        CheckConstraint("parse_method IN ('direct', 'ai', 'manual')"),
        CheckConstraint("buyer_kind IN ('company', 'self', 'other', 'unknown')"),
        CheckConstraint("ai_confidence BETWEEN 0 AND 100"),
        CheckConstraint("amount_cents >= 0"),
        CheckConstraint("tax_cents >= 0"),
        CheckConstraint(f"category IN ({_QUOTED_CATEGORIES})"),
        CheckConstraint(
            "category_source IN ('tax_class', 'keyword', 'ai', 'manual', 'default')", name="ck_invoices_category_source"
        ),
        CheckConstraint("verification_status IN ('none', 'pending', 'valid', 'invalid')"),
        CheckConstraint("total_cents = amount_cents + tax_cents"),
        Index("ix_invoices_user_status", "user_id", "status"),
        Index("ix_invoices_issue_date", "issue_date"),
        Index("ix_invoices_buyer_tax", "buyer_tax_no"),
        # “相似票”查询：销方税号 + 金额相同、已报销、开票日期相近。导入时每张可用的票都要查一次，
        # 只索引已报销的那部分，索引很小
        Index(
            "ix_invoices_similar",
            "seller_tax_no",
            "total_cents",
            postgresql_where=text("status = 'reimbursed'"),
        ),
        Index("ix_invoices_lock_expiry", "lock_expires_at", postgresql_where=text("status = 'draft_locked'")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20))

    # 识别来源
    parse_method: Mapped[str] = mapped_column(String(16))
    layout_type: Mapped[str] = mapped_column(String(32))
    invoice_type: Mapped[str | None] = mapped_column(String(32))
    ai_confidence: Mapped[int | None] = mapped_column(SmallInteger)

    # 票面。识别不出票面内容的文件（扫描件、照片、不认识的版式）也进池等人工填写，
    # 所以除了购买方类型，票面字段都允许为空；复核接口要求填全才能转为可用
    invoice_number: Mapped[str | None] = mapped_column(String(32))
    invoice_code: Mapped[str | None] = mapped_column(String(12))
    fingerprint: Mapped[str] = mapped_column(String(80), unique=True)
    seller_name: Mapped[str | None] = mapped_column(String(128))
    seller_tax_no: Mapped[str | None] = mapped_column(String(20))
    buyer_name: Mapped[str | None] = mapped_column(String(128))
    buyer_tax_no: Mapped[str | None] = mapped_column(String(20))
    buyer_kind: Mapped[str] = mapped_column(String(12))
    issue_date: Mapped[date | None] = mapped_column(Date)
    amount_cents: Mapped[int | None] = mapped_column(Integer)
    tax_cents: Mapped[int | None] = mapped_column(Integer)
    total_cents: Mapped[int | None] = mapped_column(Integer)
    total_in_words: Mapped[str | None] = mapped_column(String(64))
    extra: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))

    # 分类。没命中任何规则时 category 为“其他”、来源为 default
    category: Mapped[str | None] = mapped_column(String(8))
    category_source: Mapped[str | None] = mapped_column(String(12))

    # 查验
    verification_status: Mapped[str] = mapped_column(String(16), server_default=text("'none'"))

    # 复核
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # 锁定
    locked_by_batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id"))
    lock_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # 归档与红冲
    reimbursed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    red_flushed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    remark: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    user: Mapped[User] = relationship(foreign_keys=[user_id])
    reviewer: Mapped[User | None] = relationship(foreign_keys=[reviewed_by])
    files: Mapped[list["InvoiceFile"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="InvoiceFile.id"
    )
    items: Mapped[list["InvoiceItem"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="InvoiceItem.line_no"
    )

    @property
    def file_kinds(self) -> list[str]:
        return [f.kind for f in self.files]

    @property
    def user_name(self) -> str | None:
        """报销人的姓名，接口输出用。列表查询预先加载 user 关系，免得每行查一次。"""
        return self.user.name if self.user else None

    @property
    def reviewer_name(self) -> str | None:
        return self.reviewer.name if self.reviewer else None

    @property
    def suspect_duplicate(self) -> bool:
        """导入时发现销方和金额相同、开票日期相近的已报销票（第三层软预警）。不拦截，页面上给个提示"""
        return bool(self.extra.get("suspect_duplicate"))


class InvoiceFile(Base):
    __tablename__ = "invoice_files"
    __table_args__ = (
        CheckConstraint("kind IN ('pdf', 'ofd', 'xml', 'image')"),
        CheckConstraint("file_size_bytes >= 0"),
        Index("ix_invoices_files", "invoice_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(8))
    file_path: Mapped[str] = mapped_column(String(512))
    file_size_bytes: Mapped[int] = mapped_column(BigInteger)
    file_sha256: Mapped[str] = mapped_column(CHAR(64), unique=True)
    page_count: Mapped[int | None] = mapped_column(SmallInteger)
    page_width_mm: Mapped[float | None] = mapped_column(Numeric(6, 1))
    page_height_mm: Mapped[float | None] = mapped_column(Numeric(6, 1))
    created_at: Mapped[datetime] = created_at_col()

    invoice: Mapped[Invoice] = relationship(back_populates="files")


class InvoiceItem(Base):
    __tablename__ = "invoice_items"
    __table_args__ = (
        CheckConstraint("total_cents = amount_cents + tax_cents"),
        UniqueConstraint("invoice_id", "line_no"),
        Index("ix_invoices_items", "invoice_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"))
    line_no: Mapped[int] = mapped_column(SmallInteger)
    name: Mapped[str] = mapped_column(String(128))
    tax_category: Mapped[str | None] = mapped_column(String(64))
    tax_code: Mapped[str | None] = mapped_column(String(32))
    spec: Mapped[str | None] = mapped_column(String(64))
    quantity: Mapped[float | None] = mapped_column(Numeric(18, 4))
    unit_price: Mapped[float | None] = mapped_column(Numeric(18, 6))
    amount_cents: Mapped[int] = mapped_column(Integer)
    tax_rate: Mapped[str | None] = mapped_column(String(16))
    tax_cents: Mapped[int] = mapped_column(Integer)
    total_cents: Mapped[int] = mapped_column(Integer)
    extra: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))

    invoice: Mapped[Invoice] = relationship(back_populates="items")
