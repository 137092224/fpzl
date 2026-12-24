#!/usr/bin/env bash
# 智票通恢复（Linux）：从某次备份目录恢复数据库和发票文件目录。
#
# 用法：
#   ./scripts/restore.sh --backup-dir /srv/zpt-backups/2026-12-24_230000 --dry-run   # 先预览
#   DATABASE_URL='postgresql://zpt:密码@127.0.0.1:5432/zpt' \
#     ./scripts/restore.sh --backup-dir /srv/zpt-backups/2026-12-24_230000           # 交互确认后恢复
#   ... --yes                                                                        # 跳过确认（慎用）
#
# 注意：
# - 恢复会覆盖当前数据库；文件目录会先整体改名保留（storage.bak-<时间>），再放入备份内容。
# - 恢复前先停后端和 worker，恢复完再启动。
# - .env 里的 SECRET_KEY、AI_MASTER_KEY 必须和备份时一致，否则登录令牌失效、AI 密钥解不开。
# - 本脚本恢复 backup.sh 的产物（db.dump + storage.tar.gz）；Windows 版备份的 storage.zip 用 restore.ps1 恢复。

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"

BACKUP_DIR=""
STORAGE_DIR="$REPO_DIR/backend/data/storage"
DATABASE_URL="${DATABASE_URL:-}"
ASSUME_YES=0
DRY_RUN=0

usage() {
    cat <<'EOF'
用法: restore.sh --backup-dir DIR [选项]
  --backup-dir DIR      备份目录（必填，里面要有 db.dump 和 storage.tar.gz）
  --storage-dir DIR     发票文件目录（默认: backend/data/storage）
  --database-url URL    数据库连接串（默认读环境变量 DATABASE_URL）
  --yes                 跳过二次确认（默认要交互输入 yes）
  --dry-run             只打印将要执行的命令，不动任何文件
  -h, --help            显示本说明
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --backup-dir) BACKUP_DIR="$2"; shift 2 ;;
        --storage-dir) STORAGE_DIR="$2"; shift 2 ;;
        --database-url) DATABASE_URL="$2"; shift 2 ;;
        --yes) ASSUME_YES=1; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "未知参数: $1" >&2; usage >&2; exit 2 ;;
    esac
done

[ -n "$BACKUP_DIR" ] || { echo "错误: 必须用 --backup-dir 指定备份目录。" >&2; usage >&2; exit 2; }
[ -f "$BACKUP_DIR/db.dump" ] || { echo "错误: 备份目录里没有 db.dump: $BACKUP_DIR" >&2; exit 1; }
[ -f "$BACKUP_DIR/storage.tar.gz" ] || { echo "错误: 备份目录里没有 storage.tar.gz: $BACKUP_DIR" >&2; exit 1; }
if [ -z "$DATABASE_URL" ]; then
    echo "错误: 没有数据库连接串。请设置环境变量 DATABASE_URL，或用 --database-url 传入。" >&2
    exit 2
fi
PG_URL="${DATABASE_URL/+psycopg/}"

LOG_FILE="$BACKUP_DIR/restore.log"
log() {
    local line="[$(date '+%Y-%m-%d %H:%M:%S')] $*"
    echo "$line"
    if [ "$DRY_RUN" -eq 0 ]; then
        echo "$line" >> "$LOG_FILE"
    fi
}

run() {
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] $*" | sed -E 's#(://[^:/@]+:)[^@]*@#\1****@#g'
    else
        log "执行: $(echo "$*" | sed -E 's#(://[^:/@]+:)[^@]*@#\1****@#g')"
        "$@"
    fi
}

echo "即将从备份恢复："
echo "  备份目录: $BACKUP_DIR"
echo "  数据库:   $(echo "$PG_URL" | sed -E 's#(://[^:/@]+:)[^@]*@#\1****@#')（当前数据会被覆盖）"
echo "  文件目录: $STORAGE_DIR（现有内容会改名保留，不直接删除）"
echo "提醒: 请先停掉后端和 worker 服务，恢复完成后再启动；.env 里的密钥要和备份时一致。"

if [ "$DRY_RUN" -eq 0 ] && [ "$ASSUME_YES" -eq 0 ]; then
    printf '确认恢复？输入 yes 继续，其他任意输入取消: '
    read -r answer
    if [ "$answer" != "yes" ]; then
        echo "已取消，没有做任何修改。"
        exit 0
    fi
fi

if [ "$DRY_RUN" -eq 0 ]; then
    command -v pg_restore >/dev/null || { echo "错误: 找不到 pg_restore，请先安装 PostgreSQL 客户端工具。" >&2; exit 1; }
fi

log "开始恢复 <- $BACKUP_DIR"

# 1) 数据库：--clean --if-exists 先删同名对象再恢复
run pg_restore --clean --if-exists --no-owner --dbname="$PG_URL" "$BACKUP_DIR/db.dump"

# 2) 文件目录：现有的先改名保留，再解压备份
STORAGE_PARENT="$(dirname "$STORAGE_DIR")"
STORAGE_NAME="$(basename "$STORAGE_DIR")"
if [ -d "$STORAGE_DIR" ]; then
    run mv "$STORAGE_DIR" "$STORAGE_DIR.bak-$(date +%Y%m%d%H%M%S)"
fi
run mkdir -p "$STORAGE_PARENT"
# 包内顶层目录是备份时的目录名，解压后改回目标名（同名时这步跳过）
run tar -xzf "$BACKUP_DIR/storage.tar.gz" -C "$STORAGE_PARENT"
if [ "$DRY_RUN" -eq 0 ]; then
    # 找出刚解压出的顶层目录；若与目标名不同则改名
    top="$(tar -tzf "$BACKUP_DIR/storage.tar.gz" | head -1 | cut -d/ -f1)"
    if [ "$top" != "$STORAGE_NAME" ] && [ -d "$STORAGE_PARENT/$top" ]; then
        log "执行: mv $STORAGE_PARENT/$top $STORAGE_DIR"
        mv "$STORAGE_PARENT/$top" "$STORAGE_DIR"
    fi
fi

log "恢复完成。现在启动后端和 worker，登录确认数据和发票原件都正常。"
log "确认无误后，旧文件目录的 .bak 保留副本可以手动删除。"
