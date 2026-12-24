"""导入任务加“心跳时间”，已报销发票加相似票索引

worker 认领任务时写一次 heartbeat_at，之后每处理完一个文件更新一次。回收卡住的任务时只看心跳：
超过配置的时间（WORKER_STALE_SECONDS，默认 5 分钟）没有心跳才放回队列。
这样同时跑多个 worker 也不会把别人正在处理的任务抢走。

ix_invoices_similar 服务于“相似票”查询（销方税号 + 金额相同、已报销、开票日期相近），
导入时每张可用的票都要查一次；只索引已报销的那部分，索引很小。

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("import_tasks", sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "ix_invoices_similar",
        "invoices",
        ["seller_tax_no", "total_cents"],
        postgresql_where=sa.text("status = 'reimbursed'"),
    )


def downgrade() -> None:
    op.drop_index("ix_invoices_similar", table_name="invoices")
    op.drop_column("import_tasks", "heartbeat_at")
