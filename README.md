# 智票通

企业内部的报销与发票管理程序。员工把发票导进自己的发票池，系统直接读取票面、查重、校验、分类；之后按报销单配票、生成拼版 PDF 和明细表、套打单据。单企业自用，部署在公司内网，按 30 到 300 人设计。

需求、数据模型、技术方案、接口、页面、验收标准都在 `docs/`，先看 `docs/01-需求定稿.md`。每一片做到哪一步，以 `docs/07-验收清单.md` 为准。

## 当前进度

- **第 1 片（登录、账号管理、导入、发票池）已完成**：后端接口有自动化测试和真实票据样本回归；前端页面有登录、首次改密码、发票池（上传进度、筛选、预览、复核抽屉、改分类和备注、删除）、后台的“规则与待处理”和“用户与配额”。
- **第 2 片（A 模式与输出）、第 3 片（套打）、第 5 片（B2 配票）、第 6 片（审计与统计、后台完善）、第 4 片（AI 识别）已实现**（2026-12-24 本机实测：后端 322 个自动化测试全部通过、ruff 通过；前端类型检查、lint、格式、42 个单元测试、生产构建通过）。验收清单已逐条核对：自动化能验证的打了勾；套打坐标、明细表版式、AI 真实通道、页面人工操作还等样张、模板、密钥和真机验证（见 `docs/07-验收清单.md` 文末“待用户提供/确认清单”）。
- **页面还没有在浏览器里人工点过**，验收清单里带“页面”的条目暂未打勾。
- 部署和日常操作见 `docs/08-部署手册.md`、`docs/09-用户使用说明.md`。
- 多 AI 并行协作分工、文件边界、防矛盾统一口径与合并验收闸门见 `docs/10-多AI协作分工与边界.md`。

## 目录

```text
backend/   后端，Python 3.13 + FastAPI（app/outputs 是三件套输出生成，app/ai 是 AI 识别通道）
frontend/  前端，Vue 3 + Element Plus + Vite
docs/      需求定稿、技术验证、数据模型、技术方案、接口清单、页面清单、验收清单、
           部署手册（08）、用户使用说明（09）、多 AI 协作分工与边界（10）
scripts/   备份与恢复脚本（backup / restore，PowerShell 和 sh 两版）
spikes/    开工前的技术验证脚本，不参与正式运行
本地样本/   真实票据，含个人信息，不进版本库
```

## 环境

- Python 3.13
- [uv](https://docs.astral.sh/uv/)（Python 的包管理和运行工具）
- PostgreSQL 16 及以上

下面的命令都在 `backend` 目录下执行。

## 配置

1. 复制 `.env.example`，改名为 `.env`。
2. 填必填的：
   - `DATABASE_URL`：数据库连接。
   - `SECRET_KEY`：给令牌签名用，一串足够长的随机字符。
   - `AI_MASTER_KEY`：加密数据库里 AI 通道密钥的主密钥，用 AI 识别时必填，格式见 `.env.example`。丢了它，库里存的 AI 密钥就解不开，要单独保管。
3. 可选的 `ADMIN_INITIAL_PASSWORD`：填了，初始化时直接用它做管理员密码；不填，初始化时会提示输入。

`.env` 里有数据库密码和密钥，不要提交、不要外发。

## 首次部署

```bash
uv sync                          # 安装依赖
uv run python -m app.cli init    # 建表、建管理员账号 admin、写入默认规则
```

- `init` 可以重复执行：表结构只往前升级，管理员已存在就跳过，规则只补缺的。
- 管理员 `admin` 第一次登录必须改密码。
- **公司抬头在“规则与待处理”页填**（财务和管理员都能进）。发票的购买方是不是公司，靠它判断；不填的话所有票都不拦截，也不提示。公司全称要和发票上印的购买方名称完全一致，税号校验位不对会被拦住。其他规则（分类映射、餐补标准、差旅补贴、草稿保留天数、抬头不符的处理方式）也在这个页面改，都有默认值。
- 接口调试仍然可以用 `/api/v1/docs`。

## 启动

两种跑法，选一种：

**生产环境：两个进程**

```bash
uv run python -m app           # 接口服务
uv run python -m app.worker    # 后台任务，负责处理导入
```

`.env` 里 `WORKER_EMBEDDED` 保持 `false`（默认）。

**开发或单机：一个进程**

`.env` 里设 `WORKER_EMBEDDED=true`，只启动接口服务，后台任务在同一个进程里跑。这种模式只能起一个后端进程。

常用参数：

- `--port 8800`：默认监听 `127.0.0.1:8800`。本机调试直接开 `http://127.0.0.1:8800/api/v1/docs`。
- `--host 0.0.0.0`：让内网其他机器能访问。正式部署应该经 Nginx 转 HTTPS，见 `docs/04-技术方案.md`。
- `--reload`：开发时改了代码自动重启。
- 用 `http` 调试时 `.env` 里要设 `COOKIE_SECURE=false`，否则登录状态的 Cookie 发不回来。

## 账号

```bash
uv run python -m app.cli create-user --username zhang --name 张三 --role employee [--department 销售部]
```

密码不传 `--password` 时会提示输入。角色是 `employee`（员工）、`finance`（财务）、`admin`（管理员），后一种包含前一种的全部权限。新建的账号第一次登录必须改密码。

日常在“用户与配额”页面里做，不必用命令行。新建、重置密码的账号第一次登录必须改密码。

## 前端

- Node.js 22 及以上、pnpm。
- 开发时先按上面把后端起在 `127.0.0.1:8800`，再在 `frontend` 目录执行下面的命令。开发服务器把 `/api` 转发给后端，页面和接口同源，刷新登录状态的 Cookie 才能正常收发。

```bash
cd frontend
pnpm install
pnpm dev          # 开发服务器 http://localhost:5174
pnpm build        # 类型检查并打包到 dist/
pnpm check        # 类型检查、lint、格式检查、单元测试
pnpm gen:api      # 后端接口改了之后重新生成 src/api/schema.d.ts
```

## 测试与检查

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

- 测试用独立的数据库（默认 `zpt_test`，多 AI 并行时通过环境变量 `ZPT_TEST_DB` 隔离，没有就自动建），每个用例开始前清空，不碰 `zpt`。数据库服务要先开着。
- 测试里的票据都是程序生成的假票。`tests/test_parsing_samples.py` 另外用 `本地样本/` 里的真实票据做回归，目录不在就跳过。改了 `app/parsing/` 下的代码一定要跑它。
- 改了表结构要加迁移脚本（`alembic/versions/`，按编号排），部署时执行 `uv run python -m app.cli upgrade`。
- 前端检查在 `frontend` 目录执行 `pnpm check`、`pnpm build`。后端接口有变动时先跑 `pnpm gen:api`。

## 数据和备份

- 上传的发票原件在 `backend/data/storage/`（可以用 `STORAGE_ROOT` 改），按用户分目录、文件名随机，只能通过接口、过了权限检查才能读。
- 这个目录和数据库要一起备份：只有数据库没有文件，发票就看不了原件；只有文件没有数据库，就不知道每个文件是谁的。`.env`（含 `SECRET_KEY`、`AI_MASTER_KEY`）也要单独保管备份。
- 备份和恢复用 `scripts/` 里的脚本：`backup.ps1` / `backup.sh`（按日期备份、保留 30 天，支持 `-WhatIf` / `--dry-run` 预览），`restore.ps1` / `restore.sh`（恢复前二次确认）。每晚自动备份的计划任务/cron 设置、完整部署步骤（Nginx、HTTPS、开机自启）见 `docs/08-部署手册.md`。
