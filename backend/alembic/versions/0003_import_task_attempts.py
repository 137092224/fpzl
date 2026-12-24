"""导入任务加“尝试次数”

worker 处理任务时可能异常退出（比如某个坏文件让解析库崩溃）。重启后任务要放回队列重试，
用 attempts 记录被认领过几次；超过 3 次就不再重试、标成失败，
免得一个坏任务让 worker 反复崩溃，还把排在后面的上传全堵住。

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("import_tasks", sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")))


def downgrade() -> None:
    op.drop_column("import_tasks", "attempts")
