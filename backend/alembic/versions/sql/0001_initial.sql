-- 智票通 第一版 数据模型 v0.1（PostgreSQL 15+）
-- 金额一律用整数“分”；时间用 timestamptz；枚举用 VARCHAR + CHECK；业务记录不物理删除

CREATE TABLE users (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username            VARCHAR(64)  NOT NULL UNIQUE,
    password_hash       VARCHAR(255) NOT NULL,
    name                VARCHAR(64)  NOT NULL,
    department          VARCHAR(64),
    job_title           VARCHAR(64),                       -- 职别，差旅费报销单要用
    role                VARCHAR(16)  NOT NULL CHECK (role IN ('employee', 'finance', 'admin')),
    storage_quota_bytes BIGINT       NOT NULL DEFAULT 1073741824,
    storage_used_bytes  BIGINT       NOT NULL DEFAULT 0 CHECK (storage_used_bytes >= 0),
    is_active           BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE TABLE refresh_tokens (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id     BIGINT      NOT NULL REFERENCES users(id),
    token_hash  CHAR(64)    NOT NULL UNIQUE,
    expires_at  TIMESTAMPTZ NOT NULL,
    revoked_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE invoices (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id             BIGINT       NOT NULL REFERENCES users(id),
    status              VARCHAR(20)  NOT NULL CHECK (status IN
                        ('pending_review', 'available', 'draft_locked', 'submitted_locked', 'reimbursed', 'held')),
    -- 识别来源
    parse_method        VARCHAR(16)  NOT NULL CHECK (parse_method IN ('direct', 'ai', 'manual')),
    layout_type         VARCHAR(32)  NOT NULL,             -- esh_pdf、vat_pdf、esh_xml、ofd、image、unknown
    invoice_type        VARCHAR(32)  NOT NULL,             -- 数电票普票、数电票专票、增值税电子普通发票、火车票、行程单、定额票、其他
    ai_confidence       SMALLINT     CHECK (ai_confidence BETWEEN 0 AND 100),
    -- 票面
    invoice_number      VARCHAR(32),
    invoice_code        VARCHAR(12),
    fingerprint         VARCHAR(80)  NOT NULL UNIQUE,      -- ELEC:20位号码；VAT:代码:号码；IMG:文件哈希
    seller_name         VARCHAR(128) NOT NULL,
    seller_tax_no       VARCHAR(20),
    buyer_name          VARCHAR(128),
    buyer_tax_no        VARCHAR(20),
    buyer_kind          VARCHAR(12)  NOT NULL CHECK (buyer_kind IN ('company', 'self', 'other', 'unknown')),
    issue_date          DATE         NOT NULL,
    amount_cents        INTEGER      NOT NULL CHECK (amount_cents >= 0),
    tax_cents           INTEGER      NOT NULL CHECK (tax_cents >= 0),
    total_cents         INTEGER      NOT NULL,
    total_in_words      VARCHAR(64),
    extra               JSONB        NOT NULL DEFAULT '{}'::jsonb,   -- 票种特有：车牌号、通行日期、出发地、到达地
    -- 分类
    category            VARCHAR(8)   NOT NULL CHECK (category IN ('餐饮', '住宿', '加油', '交通', '其他')),
    category_source     VARCHAR(12)  NOT NULL CHECK (category_source IN ('tax_class', 'keyword', 'ai', 'manual')),
    -- 查验（第一版只留字段）
    verification_status VARCHAR(16)  NOT NULL DEFAULT 'none'
                        CHECK (verification_status IN ('none', 'pending', 'valid', 'invalid')),
    -- 复核
    reviewed_by         BIGINT       REFERENCES users(id),
    reviewed_at         TIMESTAMPTZ,
    -- 锁定
    locked_by_batch_id  BIGINT,                              -- 外键在 batches 建表后补上
    lock_expires_at     TIMESTAMPTZ,                         -- 草稿锁的过期时间（R4）
    -- 归档与红冲
    reimbursed_at       TIMESTAMPTZ,
    red_flushed_at      TIMESTAMPTZ,                         -- 被红冲的时间（R15）
    remark              VARCHAR(255),
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CHECK (total_cents = amount_cents + tax_cents)           -- 金额勾稽（R3）
);

CREATE TABLE invoice_files (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id      BIGINT       NOT NULL REFERENCES invoices(id),
    user_id         BIGINT       NOT NULL REFERENCES users(id),
    kind            VARCHAR(8)   NOT NULL CHECK (kind IN ('pdf', 'ofd', 'xml', 'image')),
    file_path       VARCHAR(512) NOT NULL,
    file_size_bytes BIGINT       NOT NULL CHECK (file_size_bytes >= 0),
    file_sha256     CHAR(64)     NOT NULL UNIQUE,            -- 同一文件全公司只收一次（R1、R2）
    page_count      SMALLINT,
    page_width_mm   NUMERIC(6, 1),
    page_height_mm  NUMERIC(6, 1),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE invoice_items (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id    BIGINT        NOT NULL REFERENCES invoices(id),
    line_no       SMALLINT      NOT NULL,
    name          VARCHAR(128)  NOT NULL,                    -- 项目名称
    tax_category  VARCHAR(64),                              -- 税收分类简称，如“运输服务”
    tax_code      VARCHAR(32),                               -- 税收分类编码
    spec          VARCHAR(64),
    quantity      NUMERIC(18, 4),
    unit_price    NUMERIC(18, 6),
    amount_cents  INTEGER       NOT NULL,                    -- 折扣行为负
    tax_rate      VARCHAR(16),                               -- 6%、3%、免税、不征税
    tax_cents     INTEGER       NOT NULL,
    total_cents   INTEGER       NOT NULL,
    extra         JSONB         NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (invoice_id, line_no),
    CHECK (total_cents = amount_cents + tax_cents)
);

CREATE TABLE batches (
    id                      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_no                VARCHAR(24)  NOT NULL UNIQUE,    -- 形如 BX-202609-0001
    user_id                 BIGINT       NOT NULL REFERENCES users(id),
    title                   VARCHAR(128) NOT NULL,
    source_mode             VARCHAR(4)   NOT NULL CHECK (source_mode IN ('A', 'B2')),
    voucher_type            VARCHAR(16)  NOT NULL CHECK (voucher_type IN ('simaa', 'kingdee')),
    status                  VARCHAR(16)  NOT NULL CHECK (status IN ('draft', 'submitted', 'archived')),
    -- 汇总
    invoice_total_cents     INTEGER      NOT NULL DEFAULT 0,
    allowance_total_cents   INTEGER      NOT NULL DEFAULT 0,
    unvouchered_total_cents INTEGER      NOT NULL DEFAULT 0, -- 标为“无票支出”的金额（R6）
    grand_total_cents       INTEGER      NOT NULL DEFAULT 0,
    loan_cents              INTEGER      NOT NULL DEFAULT 0, -- 原借款
    -- B2 规则快照
    meal_rate_cents         INTEGER,
    meal_strategy           VARCHAR(4)   CHECK (meal_strategy IN ('A', 'B')),
    -- 差旅信息（金蝶差旅费报销单）
    trip_start_date         DATE,
    trip_end_date           DATE,
    trip_days               SMALLINT,
    trip_route              VARCHAR(128),                     -- 起讫地点
    trip_purpose            VARCHAR(255),                     -- 出差事由
    -- 流转
    submitted_at            TIMESTAMPTZ,
    submitted_by            BIGINT       REFERENCES users(id),
    archived_at             TIMESTAMPTZ,
    archived_by             BIGINT       REFERENCES users(id),
    returned_at             TIMESTAMPTZ,
    returned_by             BIGINT       REFERENCES users(id),
    return_reason           VARCHAR(255),
    deleted_at              TIMESTAMPTZ,                      -- 只有草稿可以删除
    created_at              TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at              TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CHECK (grand_total_cents = invoice_total_cents + allowance_total_cents + unvouchered_total_cents)
);

CREATE TABLE batch_rows (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id        BIGINT      NOT NULL REFERENCES batches(id),
    row_no          SMALLINT    NOT NULL,
    expense_date    DATE        NOT NULL,
    project         VARCHAR(64) NOT NULL,
    meal_cents      INTEGER     NOT NULL DEFAULT 0 CHECK (meal_cents >= 0),
    lodging_cents   INTEGER     NOT NULL DEFAULT 0 CHECK (lodging_cents >= 0),
    fuel_cents      INTEGER     NOT NULL DEFAULT 0 CHECK (fuel_cents >= 0),
    transport_cents INTEGER     NOT NULL DEFAULT 0 CHECK (transport_cents >= 0),
    other_cents     INTEGER     NOT NULL DEFAULT 0 CHECK (other_cents >= 0),
    note            VARCHAR(255),
    UNIQUE (batch_id, row_no)
);

CREATE TABLE batch_cell_matches (
    id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_row_id      BIGINT      NOT NULL REFERENCES batch_rows(id),
    category          VARCHAR(8)  NOT NULL CHECK (category IN ('餐饮', '住宿', '加油', '交通', '其他')),
    amount_cents      INTEGER     NOT NULL CHECK (amount_cents > 0),      -- 格子金额
    allowance_cents   INTEGER     NOT NULL DEFAULT 0 CHECK (allowance_cents >= 0),
    invoice_cents     INTEGER     NOT NULL DEFAULT 0 CHECK (invoice_cents >= 0),
    missing_cents     INTEGER     NOT NULL DEFAULT 0 CHECK (missing_cents >= 0),
    unvouchered_cents INTEGER     NOT NULL DEFAULT 0 CHECK (unvouchered_cents >= 0),
    match_method      VARCHAR(16) NOT NULL CHECK (match_method IN ('auto', 'manual')),
    UNIQUE (batch_row_id, category),
    CHECK (amount_cents = allowance_cents + invoice_cents + missing_cents + unvouchered_cents)
);

CREATE TABLE batch_allowances (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id     BIGINT      NOT NULL REFERENCES batches(id),
    kind         VARCHAR(16) NOT NULL CHECK (kind IN ('travel', 'meal', 'lodging_saving')),
    start_date   DATE        NOT NULL,
    end_date     DATE        NOT NULL,
    place        VARCHAR(64),
    days         SMALLINT    NOT NULL CHECK (days > 0),
    rate_cents   INTEGER     NOT NULL CHECK (rate_cents >= 0),
    amount_cents INTEGER     NOT NULL CHECK (amount_cents >= 0),
    CHECK (end_date >= start_date),
    CHECK (amount_cents = days * rate_cents)
);

CREATE TABLE batch_invoice_mappings (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id        BIGINT      NOT NULL REFERENCES batches(id),
    invoice_id      BIGINT      NOT NULL REFERENCES invoices(id),
    cell_match_id   BIGINT      REFERENCES batch_cell_matches(id),   -- 为空表示 A 模式直接勾选
    allocated_cents INTEGER     NOT NULL CHECK (allocated_cents > 0), -- 这张票分到该格子的金额
    locked_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    released_at     TIMESTAMPTZ,                                     -- 移出批次或批次作废的时间
    created_by      BIGINT      NOT NULL REFERENCES users(id)
);

CREATE TABLE batch_outputs (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id     BIGINT       NOT NULL REFERENCES batches(id),
    kind         VARCHAR(16)  NOT NULL CHECK (kind IN ('merged_pdf', 'detail_xlsx', 'voucher_pdf')),
    file_path    VARCHAR(512) NOT NULL,
    file_sha256  CHAR(64)     NOT NULL,
    params       JSONB        NOT NULL DEFAULT '{}'::jsonb,      -- 拼版方式、角标、偏移
    generated_by BIGINT       NOT NULL REFERENCES users(id),
    generated_at TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE TABLE print_offsets (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id      BIGINT       NOT NULL REFERENCES users(id),
    voucher_type VARCHAR(16)  NOT NULL CHECK (voucher_type IN ('simaa', 'kingdee')),
    printer_name VARCHAR(128) NOT NULL DEFAULT '',
    offset_x_mm  NUMERIC(6, 1) NOT NULL DEFAULT 0,
    offset_y_mm  NUMERIC(6, 1) NOT NULL DEFAULT 0,
    updated_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    UNIQUE (user_id, voucher_type, printer_name)
);

CREATE TABLE settings_rules (
    key         VARCHAR(64)  PRIMARY KEY,
    value       JSONB        NOT NULL,
    description VARCHAR(255) NOT NULL,
    updated_by  BIGINT       NOT NULL REFERENCES users(id),
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE TABLE ai_model_configs (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name          VARCHAR(64)  NOT NULL,
    provider      VARCHAR(32)  NOT NULL,
    model         VARCHAR(64)  NOT NULL,
    capability    VARCHAR(16)  NOT NULL CHECK (capability IN ('vision', 'text')),
    base_url      VARCHAR(255) NOT NULL,
    api_key_enc   TEXT         NOT NULL,          -- AES-256-GCM 密文，主密钥放环境变量
    api_key_nonce CHAR(24)     NOT NULL,          -- 12 字节随机数的十六进制
    is_primary    BOOLEAN      NOT NULL DEFAULT FALSE,
    priority      SMALLINT     NOT NULL DEFAULT 0,
    enabled       BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE TABLE ai_usage_logs (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id         BIGINT      NOT NULL REFERENCES users(id),
    model_config_id BIGINT      NOT NULL REFERENCES ai_model_configs(id),
    invoice_id      BIGINT      REFERENCES invoices(id),
    purpose         VARCHAR(16) NOT NULL CHECK (purpose IN ('extract', 'classify')),
    input_tokens    INTEGER     NOT NULL DEFAULT 0,
    output_tokens   INTEGER     NOT NULL DEFAULT 0,
    latency_ms      INTEGER     NOT NULL DEFAULT 0,
    ok              BOOLEAN     NOT NULL,
    error           VARCHAR(512),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE import_tasks (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id     BIGINT      NOT NULL REFERENCES users(id),
    source      VARCHAR(16) NOT NULL DEFAULT 'upload' CHECK (source IN ('upload', 'link')),
    status      VARCHAR(16) NOT NULL CHECK (status IN ('queued', 'running', 'done', 'failed', 'cancelled')),
    total_count INTEGER     NOT NULL DEFAULT 0,
    done_count  INTEGER     NOT NULL DEFAULT 0,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    error       VARCHAR(512)
);

CREATE TABLE import_items (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_id     BIGINT       NOT NULL REFERENCES import_tasks(id),
    file_name   VARCHAR(255) NOT NULL,
    file_sha256 CHAR(64),
    result      VARCHAR(24)  NOT NULL CHECK (result IN
                ('ok', 'review', 'duplicate_file', 'duplicate_invoice', 'red_invoice',
                 'held_title', 'quota_exceeded', 'parse_failed')),
    invoice_id  BIGINT       REFERENCES invoices(id),
    message     VARCHAR(512),
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE TABLE audit_logs (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_id    BIGINT      NOT NULL REFERENCES users(id),
    action      VARCHAR(64) NOT NULL,           -- invoice.category_change、batch.archive、batch.unarchive、rule.update
    entity_type VARCHAR(32) NOT NULL,
    entity_id   BIGINT      NOT NULL,
    detail      JSONB       NOT NULL DEFAULT '{}'::jsonb,
    ip          INET,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- invoices 先于 batches 建表，锁定批次的外键在这里补上
ALTER TABLE invoices
    ADD CONSTRAINT fk_invoices_locking_batch
    FOREIGN KEY (locked_by_batch_id) REFERENCES batches(id);

-- 一张发票同一时间只属于一个批次，这由 invoices.locked_by_batch_id（单值）和锁票时的条件更新保证。
-- 同一张票分到同批次的多个格子时，映射表里每个格子一行，所以这里不能对 invoice_id 加唯一索引。
CREATE INDEX ix_mappings_invoice_active ON batch_invoice_mappings (invoice_id) WHERE released_at IS NULL;

CREATE INDEX ix_invoices_user_status  ON invoices (user_id, status);
CREATE INDEX ix_invoices_issue_date   ON invoices (issue_date);
CREATE INDEX ix_invoices_buyer_tax    ON invoices (buyer_tax_no);
CREATE INDEX ix_invoices_lock_expiry  ON invoices (lock_expires_at) WHERE status = 'draft_locked';
CREATE INDEX ix_invoices_files        ON invoice_files (invoice_id);
CREATE INDEX ix_invoices_items        ON invoice_items (invoice_id);
CREATE INDEX ix_batches_user_status   ON batches (user_id, status);
CREATE INDEX ix_batches_rows          ON batch_rows (batch_id);
CREATE INDEX ix_mappings_batch_active ON batch_invoice_mappings (batch_id) WHERE released_at IS NULL;
CREATE INDEX ix_import_items_task     ON import_items (task_id);
CREATE INDEX ix_audit_entity          ON audit_logs (entity_type, entity_id, created_at);
CREATE INDEX ix_ai_usage_created      ON ai_usage_logs (created_at);
