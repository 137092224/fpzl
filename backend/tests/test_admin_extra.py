"""后台补充接口：AI 用量、审计日志、统计、历史导入。"""

import io
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from sqlalchemy import select

from app.audit import audit
from app.core.config import get_settings
from app.models import AiModelConfig, AiUsageLog, AuditLog, Batch, Invoice
from tests.conftest import bearer, login, make_user

ADMIN = "/api/v1/admin"


def make_admin(client, db):
    admin = make_user(db, "admin", role="admin", name="管理员")
    return admin, bearer(login(client, "admin", "password123"))


def make_channel(db, name="视觉通道") -> AiModelConfig:
    channel = AiModelConfig(
        name=name,
        provider="example",
        model="vision-1",
        capability="vision",
        base_url="https://example.invalid/v1",
        api_key_enc="AAAA",
        api_key_nonce="00" * 12,
        is_primary=True,
        priority=0,
        enabled=True,
    )
    db.add(channel)
    db.commit()
    return channel


def make_invoice(db, user, number: str, status="available", created_at=None, **overrides) -> Invoice:
    invoice = Invoice(
        user_id=user.id,
        status=status,
        parse_method="direct",
        layout_type="esh_pdf",
        invoice_number=number,
        fingerprint=f"ELEC:{number}",
        buyer_kind="unknown",
        amount_cents=2651,
        tax_cents=80,
        total_cents=2731,
        extra={},
    )
    if created_at is not None:
        invoice.created_at = created_at
    for key, value in overrides.items():
        setattr(invoice, key, value)
    db.add(invoice)
    db.commit()
    return invoice


# ---------------------------------------------------------------- AI 用量


def test_ai_usage_filters_and_summary(client, db):
    _, headers = make_admin(client, db)
    zhang = make_user(db, "zhang", name="张三")
    li = make_user(db, "li", name="李四")
    channel = make_channel(db)
    other = make_channel(db, name="备用通道")
    now = datetime.now(UTC)
    rows = [
        # user, channel, ok, in, out, latency, when
        (zhang, channel, True, 100, 20, 1000, now),
        (zhang, channel, False, 50, 0, 3000, now),
        (li, other, True, 200, 40, 2000, now),
        (zhang, channel, True, 999, 999, 9999, now - timedelta(days=40)),
    ]
    for user, model, ok, tokens_in, tokens_out, latency, when in rows:
        db.add(
            AiUsageLog(
                user_id=user.id,
                model_config_id=model.id,
                purpose="extract",
                input_tokens=tokens_in,
                output_tokens=tokens_out,
                latency_ms=latency,
                ok=ok,
                error=None if ok else "boom",
                created_at=when,
            )
        )
    db.commit()

    everything = client.get(f"{ADMIN}/ai-usage", headers=headers).json()
    assert everything["total"] == 4
    assert everything["summary"]["total_calls"] == 4
    assert everything["summary"]["failed_calls"] == 1
    assert {item["user_name"] for item in everything["items"]} == {"张三", "李四"}
    assert {item["model_name"] for item in everything["items"]} == {"视觉通道", "备用通道"}

    by_user = client.get(f"{ADMIN}/ai-usage", headers=headers, params={"user_id": zhang.id}).json()
    assert by_user["summary"] == {
        "total_calls": 3,
        "total_input_tokens": 1149,
        "total_output_tokens": 1019,
        "avg_latency_ms": round((1000 + 3000 + 9999) / 3, 2),
        "failed_calls": 1,
    }

    failed = client.get(f"{ADMIN}/ai-usage", headers=headers, params={"ok": False}).json()
    assert failed["total"] == 1 and failed["items"][0]["error"] == "boom"

    by_model = client.get(f"{ADMIN}/ai-usage", headers=headers, params={"model_config_id": other.id}).json()
    assert by_model["total"] == 1

    # 日期筛选按 Asia/Shanghai 零点切分：这里的“今天”也要取北京时间的日期，
    # 否则在 UTC 16:00 之后跑测试，当天 0 点后（北京时间次日）创建的行会被算到明天
    today = now.astimezone(ZoneInfo("Asia/Shanghai")).date().isoformat()
    recent = client.get(f"{ADMIN}/ai-usage", headers=headers, params={"date_from": today, "date_to": today}).json()
    assert recent["total"] == 3  # date_to 含当天全天，40 天前那条不在内

    paged = client.get(f"{ADMIN}/ai-usage", headers=headers, params={"page_size": 2}).json()
    assert len(paged["items"]) == 2 and paged["total"] == 4
    assert paged["summary"]["total_calls"] == 4  # summary 不分页


def test_date_bound_uses_shanghai_midnight():
    """P2-4：纯日期按 Asia/Shanghai（UTC+8）零点切分，不是 UTC 零点。"""
    from app.api.admin_extra import _date_bound

    assert _date_bound("2026-12-24", end=False) == datetime(2026, 12, 23, 16, 0, tzinfo=UTC)
    assert _date_bound("2026-12-24", end=True) == datetime(2026, 12, 24, 16, 0, tzinfo=UTC)
    assert _date_bound(None, end=False) is None


def test_monthly_imports_groups_by_shanghai_month(db):
    """P2-4：月度统计按北京时间的月份聚合——月初 UTC 时间已是北京时间次月 1 日的票，
    算进次月，不算进上月。"""
    from app.api.admin_extra import _monthly_imports

    user = make_user(db, "zhang")
    now_shanghai = datetime.now(ZoneInfo("Asia/Shanghai"))
    first_of_month = datetime(now_shanghai.year, now_shanghai.month, 1, tzinfo=ZoneInfo("Asia/Shanghai"))
    prev_month = first_of_month - timedelta(days=1)
    # A：北京时间上月最后一天 23:00（UTC 当天 15:00）；B：北京时间本月 1 日 01:00（UTC 上月最后一天 17:00）
    make_invoice(db, user, "26123456789012345678", created_at=first_of_month.astimezone(UTC) - timedelta(hours=1))
    make_invoice(db, user, "26987654321012345678", created_at=first_of_month.astimezone(UTC) + timedelta(hours=1))
    by_month = {row.month: row.count for row in _monthly_imports(db)}
    assert by_month[first_of_month.strftime("%Y-%m")] == 1
    assert by_month[prev_month.strftime("%Y-%m")] == 1


# ---------------------------------------------------------------- 审计日志


def test_audit_logs_filters(client, db):
    admin, headers = make_admin(client, db)
    zhang = make_user(db, "zhang", name="张三")
    audit(db, admin.id, "user.update", "user", zhang.id, {"after": {"name": "张三丰"}})
    audit(db, zhang.id, "invoice.update", "invoice", 7, {})
    audit(db, admin.id, "rule.update", "rule", 0, {"key": "company.info"})
    db.commit()

    everything = client.get(f"{ADMIN}/audit-logs", headers=headers).json()
    assert everything["total"] == 3
    assert {item["actor_name"] for item in everything["items"]} == {"管理员", "张三"}

    by_actor = client.get(f"{ADMIN}/audit-logs", headers=headers, params={"actor_id": admin.id}).json()
    assert by_actor["total"] == 2
    by_action = client.get(f"{ADMIN}/audit-logs", headers=headers, params={"action": "invoice.update"}).json()
    assert by_action["total"] == 1 and by_action["items"][0]["entity_id"] == 7
    by_entity = client.get(
        f"{ADMIN}/audit-logs",
        headers=headers,
        params={"entity_type": "rule", "entity_id": 0},
    ).json()
    assert by_entity["total"] == 1 and by_entity["items"][0]["detail"]["key"] == "company.info"

    finance = bearer(login(client, "fin", "password123")) if make_user(db, "fin", role="finance") else None
    assert client.get(f"{ADMIN}/audit-logs", headers=finance).status_code == 403


# ---------------------------------------------------------------- 统计


def test_stats(client, db):
    _, headers = make_admin(client, db)
    zhang = make_user(db, "zhang", name="张三")
    zhang.storage_used_bytes = 12345
    db.commit()
    make_invoice(db, zhang, "26123456789012345678", status="available")
    make_invoice(db, zhang, "26987654321012345678", status="pending_review")
    make_invoice(db, zhang, "26111111111111111111", status="held")
    make_invoice(db, zhang, "26222222222222222222", status="reimbursed")
    for index, status in enumerate(("draft", "submitted", "archived")):
        db.add(
            Batch(
                batch_no=f"BX-TEST-{index}",
                user_id=zhang.id,
                title="测试批次",
                source_mode="A",
                voucher_type="simaa",
                status=status,
            )
        )
    channel = make_channel(db)
    now = datetime.now(UTC)
    db.add_all(
        [
            AiUsageLog(user_id=zhang.id, model_config_id=channel.id, purpose="extract", ok=True),
            AiUsageLog(user_id=zhang.id, model_config_id=channel.id, purpose="extract", ok=False),
            AiUsageLog(
                user_id=zhang.id,
                model_config_id=channel.id,
                purpose="extract",
                ok=False,
                created_at=now - timedelta(days=31),
            ),
        ]
    )
    db.commit()

    stats = client.get(f"{ADMIN}/stats", headers=headers).json()
    assert stats["invoice_status_counts"] == {
        "pending_review": 1,
        "available": 1,
        "draft_locked": 0,
        "submitted_locked": 0,
        "reimbursed": 1,
        "held": 1,
    }
    assert (stats["pending_review"], stats["held"]) == (1, 1)
    assert stats["total_users"] == 2
    assert stats["storage_used_bytes"] == 12345
    assert stats["storage_quota_bytes"] == 2 * 1073741824
    assert stats["batch_status_counts"] == {"draft": 1, "submitted": 1, "archived": 1}
    assert len(stats["monthly_imports"]) == 12
    assert stats["monthly_imports"][-1]["count"] == 4  # 本月导入 4 张
    assert (stats["ai_calls_30d"], stats["ai_failed_30d"]) == (2, 1)

    # 财务能看统计，员工不能
    make_user(db, "fin", role="finance")
    assert client.get(f"{ADMIN}/stats", headers=bearer(login(client, "fin", "password123"))).status_code == 200
    assert client.get(f"{ADMIN}/stats", headers=bearer(login(client, "zhang", "password123"))).status_code == 403


# ---------------------------------------------------------------- 历史导入


def history_xlsx(rows: list[list], header=None) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(
        header or ["发票号码", "销方名称", "购买方名称", "开票日期", "金额", "税额", "价税合计", "分类", "报销人账号"]
    )
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def post_history(client, headers, data: bytes, **form):
    files = {
        "file": (
            "history.xlsx",
            io.BytesIO(data),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    }
    return client.post(f"{ADMIN}/history-import", headers=headers, files=files, data=form)


def test_history_preview_does_not_store(client, db):
    _, headers = make_admin(client, db)
    make_user(db, "zhang", name="张三")
    data = history_xlsx(
        [
            [
                "26123456789012345678",
                "测试乙有限公司",
                "测试甲有限公司",
                "2026-02-11",
                26.51,
                0.80,
                27.31,
                "交通",
                "zhang",
            ],
            ["26987654321012345678", "乙", "甲", "2026-02-12", 10, 0, 10, "餐饮", "nobody"],
            ["26123456789012345678", "乙", "甲", "2026-02-11", 26.51, 0.80, 27.31, "交通", "zhang"],
            ["", "乙", "甲", "2026-02-11", 1, 0, 1, "交通", "zhang"],
        ]
    )
    resp = post_history(client, headers, data, preview="true")
    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert result["preview"] is True
    assert (result["total"], result["valid"], result["invalid"]) == (4, 2, 2)
    assert result["duplicates"] == ["26123456789012345678"]  # 表内重复
    assert len(result["rows"]) == 4
    assert result["rows"][0]["total_cents"] == 2731  # 元转分
    assert {e["row"] for e in result["errors"]} == {3, 5}
    assert db.scalar(select(Invoice.id)) is None  # 预览不入库


def test_history_import_stores_reimbursed_and_blocks_duplicates(client, db):
    admin, headers = make_admin(client, db)
    zhang = make_user(db, "zhang", name="张三")
    data = history_xlsx(
        [
            [
                "26123456789012345678",
                "测试乙有限公司",
                "测试甲有限公司",
                "2026-02-11",
                26.51,
                0.80,
                27.31,
                "交通",
                "zhang",
            ],
            ["26987654321012345678", "乙", "甲", "2026-02-12", 10, 0, 10, "不存在的类", "zhang"],
            ["26123456789012345678", "乙", "甲", "2026-02-11", 26.51, 0.80, 27.31, "交通", "zhang"],
        ]
    )
    resp = post_history(client, headers, data, preview="false")
    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert (result["imported"], result["duplicates_count"], result["invalid"]) == (2, 1, 0)
    invoices = db.scalars(select(Invoice).order_by(Invoice.id)).all()
    assert len(invoices) == 2
    first, second = invoices
    assert (first.status, first.parse_method, first.layout_type) == ("reimbursed", "manual", "history")
    assert first.user_id == zhang.id and first.reimbursed_at is not None
    assert first.category == "交通" and second.category == "其他"  # 分类不合法归其他
    db.refresh(zhang)
    assert zhang.storage_used_bytes == 0  # 无文件不扣配额

    # 再导一遍：全部重复拦截
    again = post_history(client, headers, data, preview="false").json()
    assert (again["imported"], again["duplicates_count"]) == (0, 3)

    actions = [row.action for row in db.scalars(select(AuditLog))]
    assert actions.count("admin.history_import") == 2
    assert admin.id


def test_history_import_cents_columns_and_fixed_user(client, db):
    _, headers = make_admin(client, db)
    zhang = make_user(db, "zhang", name="张三")
    data = history_xlsx(
        [["26123456789012345678", "乙", "甲", "2026-02-11", 2651, 80, 2731, "交通", ""]],
        header=[
            "发票号码",
            "销方名称",
            "购买方名称",
            "开票日期",
            "金额（分）",
            "税额（分）",
            "价税合计（分）",
            "分类",
            "报销人账号",
        ],
    )
    # 给了 user_id 就全部归该用户，报销人账号列不用填
    resp = post_history(client, headers, data, preview="false", user_id=str(zhang.id))
    assert resp.status_code == 200, resp.text
    assert resp.json()["imported"] == 1
    invoice = db.scalar(select(Invoice))
    assert invoice.total_cents == 2731 and invoice.user_id == zhang.id  # 表头含“分”按分读，不乘 100

    missing_user = post_history(client, headers, data, preview="false", user_id="999")
    assert missing_user.status_code == 404


def test_history_import_rejects_bad_file(client, db):
    _, headers = make_admin(client, db)
    resp = post_history(client, headers, b"not an xlsx", preview="true")
    assert resp.status_code == 400
    no_number = history_xlsx([["乙"]], header=["销方名称"])
    assert post_history(client, headers, no_number, preview="true").status_code == 400


def test_history_import_size_limit_setting():
    assert get_settings().history_import_max_bytes == 20 * 1024 * 1024


def test_user_options_readable_by_finance_and_admin_with_minimal_fields(client, db):
    """QA-E3：财务和管理员可读只读用户简表用于按姓名筛选，普通员工 403；不返回配额/密码等敏感字段。"""
    make_user(db, "emp", name="张三")
    make_user(db, "fin", role="finance", name="财务丙")
    make_user(db, "boss", role="admin", name="管理员丁")

    assert client.get(f"{ADMIN}/user-options").status_code == 401
    emp_headers = bearer(login(client, "emp", "password123"))
    assert client.get(f"{ADMIN}/user-options", headers=emp_headers).status_code == 403

    for username in ("fin", "boss"):
        headers = bearer(login(client, username, "password123"))
        resp = client.get(f"{ADMIN}/user-options", headers=headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["total"] == 3
        assert [item["name"] for item in data["items"]] == ["张三", "财务丙", "管理员丁"]
        for item in data["items"]:
            assert set(item.keys()) == {"id", "username", "name", "is_active"}
