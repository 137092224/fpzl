"""初始表结构：执行 docs/03-数据模型.md 第 4 节的 DDL

Revision ID: 0001
Revises:
"""

from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SQL_FILE = Path(__file__).parent / "sql" / "0001_initial.sql"

# 回滚时按依赖关系的反序删表
TABLES = [
    "audit_logs",
    "import_items",
    "import_tasks",
    "ai_usage_logs",
    "ai_model_configs",
    "settings_rules",
    "print_offsets",
    "batch_outputs",
    "batch_invoice_mappings",
    "batch_allowances",
    "batch_cell_matches",
    "batch_rows",
    "batches",
    "invoice_items",
    "invoice_files",
    "invoices",
    "refresh_tokens",
    "users",
]


def _statements():
    """每条语句以行尾的分号结束，按这个切分。"""
    buf: list[str] = []
    for line in SQL_FILE.read_text(encoding="utf-8").splitlines():
        buf.append(line)
        if line.rstrip().endswith(";"):
            yield "\n".join(buf)
            buf = []


def upgrade() -> None:
    for statement in _statements():
        op.execute(statement)


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
