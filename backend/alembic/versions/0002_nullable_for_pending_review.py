"""待复核的发票允许票面字段为空

识别不出票面内容的文件（扫描件、照片、暂不支持的版式）也要进发票池，等人工填写。
这些票在复核之前没有票种、开票日期、金额、销方等字段，列不允许为空就只能填假值，
所以改成允许为空。能把它们转为“可用”的只有复核接口，它会要求这些字段全部填齐。

同时给分类来源加一个取值 default：映射表和关键词都没命中时归入“其他”，
和人工选的“其他”区分开。

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

# 复核之前可能没有值的列
NULLABLE = (
    "invoice_type",
    "seller_name",
    "issue_date",
    "amount_cents",
    "tax_cents",
    "total_cents",
    "category",
    "category_source",
)

OLD_CHECK = "category_source IN ('tax_class', 'keyword', 'ai', 'manual')"
NEW_CHECK = "ck_invoices_category_source"


def _category_source_check_name() -> str:
    """初始 DDL 没给这个约束起名，名字是 PostgreSQL 自动生成的，按内容找。"""
    return op.get_bind().scalar(
        sa.text(
            "SELECT conname FROM pg_constraint "
            "WHERE conrelid = 'invoices'::regclass AND contype = 'c' "
            "AND pg_get_constraintdef(oid) LIKE '%category_source%' LIMIT 1"
        )
    )


def upgrade() -> None:
    for column in NULLABLE:
        op.alter_column("invoices", column, nullable=True)
    op.drop_constraint(_category_source_check_name(), "invoices", type_="check")
    op.create_check_constraint(
        NEW_CHECK,
        "invoices",
        "category_source IS NULL OR category_source IN ('tax_class', 'keyword', 'ai', 'manual', 'default')",
    )


def downgrade() -> None:
    # 回滚前先删掉没填全的待复核票，否则非空约束加不上
    op.execute(
        "DELETE FROM invoices WHERE seller_name IS NULL OR issue_date IS NULL OR total_cents IS NULL "
        "OR invoice_type IS NULL OR category IS NULL OR category_source = 'default'"
    )
    op.drop_constraint(NEW_CHECK, "invoices", type_="check")
    op.create_check_constraint("invoices_category_source_check", "invoices", OLD_CHECK)
    for column in NULLABLE:
        op.alter_column("invoices", column, nullable=False)
