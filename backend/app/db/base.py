"""模型基类。"""

from datetime import UTC, datetime

from sqlalchemy import DateTime, event, func
from sqlalchemy.orm import DeclarativeBase, mapped_column


class Base(DeclarativeBase):
    pass


def created_at_col():
    return mapped_column(DateTime(timezone=True), server_default=func.now())


def updated_at_col():
    return mapped_column(DateTime(timezone=True), server_default=func.now())


@event.listens_for(Base, "before_update")
def _touch_updated_at(mapper, connection, target) -> None:  # noqa: ARG001
    """有 updated_at 列的表，每次更新自动刷新时间。"""
    if "updated_at" in mapper.columns:
        target.updated_at = datetime.now(UTC)
