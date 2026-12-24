"""用户加“必须改密码”标记

首次登录（初始密码来自配置或管理员）和被管理员重置密码之后，必须先改掉密码才能做别的操作。
users.must_change_password 为真时，除了改密码、退出、看自己的信息，其他接口一律拒绝。

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
    )


def downgrade() -> None:
    op.drop_column("users", "must_change_password")
