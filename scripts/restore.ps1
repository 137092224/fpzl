<#
.SYNOPSIS
    智票通恢复（Windows）：从某次备份目录恢复数据库和发票文件目录。

.DESCRIPTION
    - 恢复会覆盖当前数据库；文件目录会先整体改名保留（storage.bak-<时间>），再放入备份内容。
    - 恢复前先停后端和 worker 服务，恢复完再启动。
    - .env 里的 SECRET_KEY、AI_MASTER_KEY 必须和备份时一致，否则登录令牌失效、AI 密钥解不开。
    - 本脚本恢复 backup.ps1 的产物（db.dump + storage.zip）；Linux 版备份的 storage.tar.gz 用 restore.sh 恢复。
    - 默认要二次确认（输入 yes）；-Force 跳过确认；-WhatIf 只预览。

.EXAMPLE
    .\scripts\restore.ps1 -BackupDir D:\zpt-backups\2026-12-24_230000 -WhatIf   # 先预览

.EXAMPLE
    $env:DATABASE_URL = 'postgresql://zpt:密码@127.0.0.1:5432/zpt'
    .\scripts\restore.ps1 -BackupDir D:\zpt-backups\2026-12-24_230000
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    # 备份目录（必填，里面要有 db.dump 和 storage.zip）
    [Parameter(Mandatory = $true)]
    [string]$BackupDir,
    # 发票文件目录（默认：backend\data\storage；改过 STORAGE_ROOT 时用此参数指定）
    [string]$StorageDir = (Join-Path (Split-Path $PSScriptRoot -Parent) 'backend\data\storage'),
    # 数据库连接串（默认读环境变量 DATABASE_URL）
    [string]$DatabaseUrl = $env:DATABASE_URL,
    # 跳过二次确认（慎用）
    [switch]$Force
)

$ErrorActionPreference = 'Stop'

$DbFile = Join-Path $BackupDir 'db.dump'
$ZipFile = Join-Path $BackupDir 'storage.zip'
if (-not (Test-Path $DbFile)) { throw "备份目录里没有 db.dump: $BackupDir" }
if (-not (Test-Path $ZipFile)) { throw "备份目录里没有 storage.zip: $BackupDir" }
if ([string]::IsNullOrWhiteSpace($DatabaseUrl)) {
    throw '没有数据库连接串。请设置环境变量 DATABASE_URL，或用 -DatabaseUrl 传入。'
}
$PgUrl = $DatabaseUrl -replace '\+psycopg', ''
$MaskedUrl = $PgUrl -replace '(://[^:/@]+:)[^@]*@', '$1****@'
$LogFile = Join-Path $BackupDir 'restore.log'

function Write-Log([string]$Message) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message
    Write-Host $line
    if (-not $WhatIfPreference) {
        Add-Content -Path $LogFile -Value $line -Encoding UTF8
    }
}

Write-Host '即将从备份恢复：'
Write-Host "  备份目录: $BackupDir"
Write-Host "  数据库:   $MaskedUrl（当前数据会被覆盖）"
Write-Host "  文件目录: $StorageDir（现有内容会改名保留，不直接删除）"
Write-Host '提醒: 请先停掉后端和 worker 服务，恢复完成后再启动；.env 里的密钥要和备份时一致。'

if (-not $WhatIfPreference -and -not $Force) {
    $answer = Read-Host '确认恢复？输入 yes 继续，其他任意输入取消'
    if ($answer -ne 'yes') {
        Write-Host '已取消，没有做任何修改。'
        return
    }
}
if (-not $WhatIfPreference -and -not (Get-Command pg_restore -ErrorAction SilentlyContinue)) {
    throw '找不到 pg_restore，请先安装 PostgreSQL 客户端工具并加入 PATH。'
}

Write-Log "开始恢复 <- $BackupDir"

# 1) 数据库：--clean --if-exists 先删同名对象再恢复
if ($PSCmdlet.ShouldProcess($MaskedUrl, "pg_restore $DbFile")) {
    Write-Log "执行: pg_restore --clean --if-exists --no-owner --dbname=$MaskedUrl $DbFile"
    & pg_restore --clean --if-exists --no-owner --dbname=$PgUrl $DbFile
    if ($LASTEXITCODE -ne 0) { throw "pg_restore 失败，退出码 $LASTEXITCODE" }
}

# 2) 文件目录：现有的先改名保留，再解压备份
$StorageParent = Split-Path $StorageDir -Parent
$StorageName = Split-Path $StorageDir -Leaf
if ((Test-Path $StorageDir) -and $PSCmdlet.ShouldProcess($StorageDir, '改名保留现有文件目录')) {
    $BakName = "$StorageName.bak-$(Get-Date -Format 'yyyyMMddHHmmss')"
    Write-Log "执行: Rename-Item $StorageDir -> $BakName"
    Rename-Item -Path $StorageDir -NewName $BakName
}
if ($PSCmdlet.ShouldProcess($StorageParent, "解压 $ZipFile")) {
    Write-Log "执行: Expand-Archive $ZipFile -> $StorageParent"
    Expand-Archive -Path $ZipFile -DestinationPath $StorageParent -Force
    # 包内顶层目录是备份时的目录名，若与目标名不同则改回目标名
    if (-not (Test-Path $StorageDir)) {
        $extracted = Get-ChildItem -Path $StorageParent -Directory |
            Where-Object { $_.Name -notlike "$StorageName.bak-*" } |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($extracted) {
            Write-Log "执行: Rename-Item $($extracted.FullName) -> $StorageName"
            Rename-Item -Path $extracted.FullName -NewName $StorageName
        }
    }
}

Write-Log '恢复完成。现在启动后端和 worker 服务，登录确认数据和发票原件都正常。'
Write-Log '确认无误后，旧文件目录的 .bak 保留副本可以手动删除。'
