<#
.SYNOPSIS
    智票通备份（Windows）：备份数据库（pg_dump）和发票文件目录，保留最近 N 天（默认 30 天）。

.DESCRIPTION
    连接串从环境变量 DATABASE_URL 或 -DatabaseUrl 参数读，脚本里不写死密码。
    .env 里带 +psycopg 的连接串可以直接传进来，脚本会自动去掉 +psycopg。
    每晚自动备份用计划任务手动设置，示例见 docs/08-部署手册.md 第 9 节；本脚本不装计划任务。

.EXAMPLE
    $env:DATABASE_URL = 'postgresql://zpt:密码@127.0.0.1:5432/zpt'
    .\scripts\backup.ps1 -BackupRoot D:\zpt-backups

.EXAMPLE
    .\scripts\backup.ps1 -BackupRoot D:\zpt-backups -WhatIf   # 只预览，不执行
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    # 备份根目录（默认：仓库下的 backups\）
    [string]$BackupRoot = (Join-Path (Split-Path $PSScriptRoot -Parent) 'backups'),
    # 发票文件目录（默认：backend\data\storage；改过 STORAGE_ROOT 时用此参数指定）
    [string]$StorageDir = (Join-Path (Split-Path $PSScriptRoot -Parent) 'backend\data\storage'),
    # 数据库连接串（默认读环境变量 DATABASE_URL）
    [string]$DatabaseUrl = $env:DATABASE_URL,
    # 保留天数，超期的旧备份目录删除
    [int]$RetentionDays = 30
)

$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($DatabaseUrl)) {
    throw '没有数据库连接串。请设置环境变量 DATABASE_URL，或用 -DatabaseUrl 传入。'
}
# pg_dump 不认识 SQLAlchemy 的 +psycopg 后缀，去掉
$PgUrl = $DatabaseUrl -replace '\+psycopg', ''
$MaskedUrl = $PgUrl -replace '(://[^:/@]+:)[^@]*@', '$1****@'

$Stamp = Get-Date -Format 'yyyy-MM-dd_HHmmss'
$Dest = Join-Path $BackupRoot $Stamp
$LogFile = Join-Path $Dest 'backup.log'

function Write-Log([string]$Message) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message
    Write-Host $line
    if (-not $WhatIfPreference -and (Test-Path $Dest)) {
        Add-Content -Path $LogFile -Value $line -Encoding UTF8
    }
}

if (-not (Test-Path $StorageDir)) {
    if ($WhatIfPreference) {
        Write-Warning "文件目录不存在: $StorageDir（真实执行时会报错退出）"
    } else {
        throw "文件目录不存在: $StorageDir（如改过 STORAGE_ROOT，用 -StorageDir 指定）"
    }
}
if (-not $WhatIfPreference -and -not (Get-Command pg_dump -ErrorAction SilentlyContinue)) {
    throw '找不到 pg_dump，请先安装 PostgreSQL 客户端工具并加入 PATH。'
}

if ($PSCmdlet.ShouldProcess($Dest, '创建备份目录')) {
    New-Item -ItemType Directory -Force -Path $Dest | Out-Null
}
Write-Log "开始备份 -> $Dest"
Write-Log "文件目录: $StorageDir"

# 1) 数据库：自定义格式，可用 pg_restore 恢复
$DbFile = Join-Path $Dest 'db.dump'
if ($PSCmdlet.ShouldProcess($MaskedUrl, "pg_dump 到 $DbFile")) {
    Write-Log "执行: pg_dump --format=custom --file=$DbFile $MaskedUrl"
    & pg_dump --format=custom --file=$DbFile $PgUrl
    if ($LASTEXITCODE -ne 0) { throw "pg_dump 失败，退出码 $LASTEXITCODE" }
}

# 2) 文件目录：打包成 storage.zip（包内顶层目录名为 storage 的实际目录名）
$ZipFile = Join-Path $Dest 'storage.zip'
if ($PSCmdlet.ShouldProcess($StorageDir, "打包到 $ZipFile")) {
    Write-Log "执行: Compress-Archive $StorageDir -> $ZipFile"
    Compress-Archive -Path $StorageDir -DestinationPath $ZipFile -CompressionLevel Optimal
}

# 3) 清理超期备份：只删备份根目录下形如 2026-12-24_230000 的日期目录
Write-Log "清理 $RetentionDays 天以前的旧备份（目录: $BackupRoot）"
if (Test-Path $BackupRoot) {
    $Cutoff = (Get-Date).AddDays(-$RetentionDays)
    Get-ChildItem -Path $BackupRoot -Directory |
        Where-Object { $_.Name -match '^\d{4}-\d{2}-\d{2}_\d{6}$' -and $_.LastWriteTime -lt $Cutoff } |
        ForEach-Object {
            if ($PSCmdlet.ShouldProcess($_.FullName, '删除超期备份')) {
                Write-Log "执行: Remove-Item -Recurse $($_.FullName)"
                Remove-Item -Recurse -Force $_.FullName
            }
        }
}

Write-Log "备份完成: $Dest（db.dump + storage.zip）"
Write-Log '提醒: backend\.env（含 SECRET_KEY、AI_MASTER_KEY）不在备份内，要单独保管；备份目录请再同步一份到其他机器。'
