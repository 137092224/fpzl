"""报销批次及其明细行、格子匹配、补贴、发票绑定、输出文件、套打校准。对应 03-数据模型.md。"""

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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, created_at_col, updated_at_col
from app.models.invoice import _QUOTED_CATEGORIES
from app.models.user import User


class Batch(Base):
    __tablename__ = "batches"
    __table_args__ = (
        CheckConstraint("source_mode IN ('A', 'B2')"),
        CheckConstraint("voucher_type IN ('simaa', 'kingdee')"),
        CheckConstraint("status IN ('draft', 'submitted', 'archived')"),
        CheckConstraint("meal_strategy IN ('A', 'B')"),
        CheckConstraint("grand_total_cents = invoice_total_cents + allowance_total_cents + unvouchered_total_cents"),
        Index("ix_batches_user_status", "user_id", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    batch_no: Mapped[str] = mapped_column(String(24), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(128))
    source_mode: Mapped[str] = mapped_column(String(4))
    voucher_type: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))

    # 汇总
    invoice_total_cents: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    allowance_total_cents: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    unvouchered_total_cents: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    grand_total_cents: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    loan_cents: Mapped[int] = mapped_column(Integer, server_default=text("0"))

    # B2 规则快照
    meal_rate_cents: Mapped[int | None] = mapped_column(Integer)
    meal_strategy: Mapped[str | None] = mapped_column(String(4))

    # 差旅信息
    trip_start_date: Mapped[date | None]
    trip_end_date: Mapped[date | None]
    trip_days: Mapped[int | None] = mapped_column(SmallInteger)
    trip_route: Mapped[str | None] = mapped_column(String(128))
    trip_purpose: Mapped[str | None] = mapped_column(String(255))

    # 流转
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    returned_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    return_reason: Mapped[str | None] = mapped_column(String(255))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    user: Mapped[User] = relationship(foreign_keys=[user_id])


class BatchRow(Base):
    __tablename__ = "batch_rows"
    __table_args__ = (
        UniqueConstraint("batch_id", "row_no"),
        Index("ix_batches_rows", "batch_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"))
    row_no: Mapped[int] = mapped_column(SmallInteger)
    expense_date: Mapped[date] = mapped_column(Date)
    project: Mapped[str] = mapped_column(String(64))
    meal_cents: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    lodging_cents: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    fuel_cents: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    transport_cents: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    other_cents: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    note: Mapped[str | None] = mapped_column(String(255))


class BatchCellMatch(Base):
    __tablename__ = "batch_cell_matches"
    __table_args__ = (
        UniqueConstraint("batch_row_id", "category"),
        CheckConstraint(f"category IN ({_QUOTED_CATEGORIES})"),
        CheckConstraint("amount_cents > 0"),
        CheckConstraint("match_method IN ('auto', 'manual')"),
        CheckConstraint("amount_cents = allowance_cents + invoice_cents + missing_cents + unvouchered_cents"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    batch_row_id: Mapped[int] = mapped_column(ForeignKey("batch_rows.id"))
    category: Mapped[str] = mapped_column(String(8))
    amount_cents: Mapped[int] = mapped_column(Integer)
    allowance_cents: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    invoice_cents: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    missing_cents: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    unvouchered_cents: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    match_method: Mapped[str] = mapped_column(String(16))


class BatchAllowance(Base):
    __tablename__ = "batch_allowances"
    __table_args__ = (
        CheckConstraint("kind IN ('travel', 'meal', 'lodging_saving')"),
        CheckConstraint("days > 0"),
        CheckConstraint("end_date >= start_date"),
        CheckConstraint("amount_cents = days * rate_cents"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"))
    kind: Mapped[str] = mapped_column(String(16))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    place: Mapped[str | None] = mapped_column(String(64))
    days: Mapped[int] = mapped_column(SmallInteger)
    rate_cents: Mapped[int] = mapped_column(Integer)
    amount_cents: Mapped[int] = mapped_column(Integer)


class BatchInvoiceMapping(Base):
    __tablename__ = "batch_invoice_mappings"
    __table_args__ = (
        CheckConstraint("allocated_cents > 0"),
        Index("ix_mappings_invoice_active", "invoice_id", postgresql_where=text("released_at IS NULL")),
        Index("ix_mappings_batch_active", "batch_id", postgresql_where=text("released_at IS NULL")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"))
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"))
    cell_match_id: Mapped[int | None] = mapped_column(ForeignKey("batch_cell_matches.id"))
    allocated_cents: Mapped[int] = mapped_column(Integer)
    locked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


class BatchOutput(Base):
    __tablename__ = "batch_outputs"
    __table_args__ = (CheckConstraint("kind IN ('merged_pdf', 'detail_xlsx', 'voucher_pdf')"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"))
    kind: Mapped[str] = mapped_column(String(16))
    file_path: Mapped[str] = mapped_column(String(512))
    file_sha256: Mapped[str] = mapped_column(CHAR(64))
    params: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    generated_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    generated_at: Mapped[datetime] = created_at_col()


class PrintOffset(Base):
    __tablename__ = "print_offsets"
    __table_args__ = (
        CheckConstraint("voucher_type IN ('simaa', 'kingdee')"),
        UniqueConstraint("user_id", "voucher_type", "printer_name"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    voucher_type: Mapped[str] = mapped_column(String(16))
    printer_name: Mapped[str] = mapped_column(String(128), server_default=text("''"))
    offset_x_mm: Mapped[float] = mapped_column(Numeric(6, 1), server_default=text("0"))
    offset_y_mm: Mapped[float] = mapped_column(Numeric(6, 1), server_default=text("0"))
    updated_at: Mapped[datetime] = updated_at_col()
