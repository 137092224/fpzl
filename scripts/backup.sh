#!/usr/bin/env bash
# 智票通备份（Linux）：备份数据库（pg_dump）和发票文件目录，保留最近 N 天（默认 30 天）。
#
# 用法：
#   DATABASE_URL='postgresql://zpt:密码@127.0.0.1:5432/zpt' ./scripts/backup.sh --backup-root /srv/zpt-backups
#   ./scripts/backup.sh --backup-root /srv/zpt-backups --dry-run    # 只预览，不执行
#
# 连接串从环境变量 DATABASE_URL 或 --database-url 参数读，脚本里不写死密码。
# .env 里带 +psycopg 的连接串可以直接传进来，脚本会自动去掉 +psycopg。
# 每晚自动备份用 cron 手动设置，示例见 docs/08-部署手册.md 第 9 节；本脚本不装计划任务。

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"

BACKUP_ROOT="$REPO_DIR/backups"
STORAGE_DIR="$REPO_DIR/backend/data/storage"
DATABASE_URL="${DATABASE_URL:-}"
RETENTION_DAYS=30
DRY_RUN=0

usage() {
    cat <<'EOF'
用法: backup.sh [选项]
  --backup-root DIR     备份根目录（默认: 仓库下的 backups/）
  --storage-dir DIR     发票文件目录（默认: backend/data/storage）
  --database-url URL    数据库连接串（默认读环境变量 DATABASE_URL）
  --retention-days N    保留天数，超期的旧备份目录删除（默认: 30）
  --dry-run             只打印将要执行的命令，不动任何文件
  -h, --help            显示本说明
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --backup-root) BACKUP_ROOT="$2"; shift 2 ;;
        --storage-dir) STORAGE_DIR="$2"; shift 2 ;;
        --database-url) DATABASE_URL="$2"; shift 2 ;;
        --retention-days) RETENTION_DAYS="$2"; shift 2 ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "未知参数: $1" >&2; usage >&2; exit 2 ;;
    esac
done

if [ -z "$DATABASE_URL" ]; then
    echo "错误: 没有数据库连接串。请设置环境变量 DATABASE_URL，或用 --database-url 传入。" >&2
    exit 2
fi
# pg_dump 不认识 SQLAlchemy 的 +psycopg 后缀，去掉
PG_URL="${DATABASE_URL/+psycopg/}"

STAMP="$(date +%Y-%m-%d_%H%M%S)"
DEST="$BACKUP_ROOT/$STAMP"
LOG_FILE="$DEST/backup.log"

log() {
    local line="[$(date '+%Y-%m-%d %H:%M:%S')] $*"
    echo "$line"
    if [ "$DRY_RUN" -eq 0 ]; then
        echo "$line" >> "$LOG_FILE"
    fi
}

# 执行一条命令；dry-run 时只打印。连接串里可能有密码，打印时打码。
run() {
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] $*" | sed -E 's#(://[^:/@]+:)[^@]*@#\1****@#g'
    else
        log "执行: $(echo "$*" | sed -E 's#(://[^:/@]+:)[^@]*@#\1****@#g')"
        "$@"
    fi
}

if [ "$DRY_RUN" -eq 0 ]; then
    command -v pg_dump >/dev/null || { echo "错误: 找不到 pg_dump，请先安装 PostgreSQL 客户端工具。" >&2; exit 1; }
    [ -d "$STORAGE_DIR" ] || { echo "错误: 文件目录不存在: $STORAGE_DIR（如改过 STORAGE_ROOT，用 --storage-dir 指定）" >&2; exit 1; }
    mkdir -p "$DEST"
else
    [ -d "$STORAGE_DIR" ] || echo "警告: 文件目录不存在: $STORAGE_DIR（真实执行时会报错退出）" >&2
fi

log "开始备份 -> $DEST"
log "文件目录: $STORAGE_DIR"

# 1) 数据库：自定义格式，可用 pg_restore 恢复
run pg_dump --format=custom --file="$DEST/db.dump" "$PG_URL"

# 2) 文件目录：打包成 storage.tar.gz（包内顶层目录名为 storage 的实际目录名）
STORAGE_PARENT="$(dirname "$STORAGE_DIR")"
STORAGE_NAME="$(basename "$STORAGE_DIR")"
run tar -czf "$DEST/storage.tar.gz" -C "$STORAGE_PARENT" "$STORAGE_NAME"

# 3) 清理超期备份：只删备份根目录下形如 2026-12-24_230000 的日期目录
log "清理 $RETENTION_DAYS 天以前的旧备份（目录: $BACKUP_ROOT）"
if [ -d "$BACKUP_ROOT" ]; then
    while IFS= read -r -d '' old; do
        run rm -rf "$old"
    done < <(find "$BACKUP_ROOT" -maxdepth 1 -type d -regextype posix-extended \
        -regex '.*/[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{6}' -mtime +"$RETENTION_DAYS" -print0)
fi

log "备份完成: $DEST（db.dump + storage.tar.gz）"
log "提醒: backend/.env（含 SECRET_KEY、AI_MASTER_KEY）不在备份内，要单独保管；备份目录请再同步一份到其他机器。"
