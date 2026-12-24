"""维护任务：草稿过期释放、临时输出清理、一致性检查、worker 调度间隔。"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.models import (
    AuditLog,
    Batch,
    BatchAllowance,
    BatchCellMatch,
    BatchInvoiceMapping,
    BatchOutput,
    BatchRow,
    Invoice,
)
from app.services import maintenance
from app.worker.loop import due_maintenance
from tests.conftest import make_user

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)


def make_invoice(db, user, number="26123456789012345678", total=2731, **overrides) -> Invoice:
    invoice = Invoice(
        user_id=user.id,
        status="available",
        parse_method="direct",
        layout_type="esh_pdf",
        invoice_number=number,
        fingerprint=f"ELEC:{number}",
        buyer_kind="unknown",
        amount_cents=total - 80,
        tax_cents=80,
        total_cents=total,
        extra={},
    )
    for key, value in overrides.items():
        setattr(invoice, key, value)
    db.add(invoice)
    db.commit()
    return invoice


def make_batch(db, user, batch_no="BX-TEST-1", mode="A", **totals) -> Batch:
    batch = Batch(
        batch_no=batch_no,
        user_id=user.id,
        title="测试批次",
        source_mode=mode,
        voucher_type="simaa",
        status="draft",
        invoice_total_cents=totals.get("invoice", 0),
        allowance_total_cents=totals.get("allowance", 0),
        unvouchered_total_cents=totals.get("unvouchered", 0),
        grand_total_cents=sum(totals.values()),
    )
    db.add(batch)
    db.commit()
    return batch


def lock(db, invoice, batch, allocated, expires, cell=None, created_by=None):
    invoice.status = "draft_locked"
    invoice.locked_by_batch_id = batch.id
    invoice.lock_expires_at = expires
    mapping = BatchInvoiceMapping(
        batch_id=batch.id,
        invoice_id=invoice.id,
        cell_match_id=cell.id if cell else None,
        allocated_cents=allocated,
        created_by=created_by or batch.user_id,
    )
    db.add(mapping)
    db.commit()
    return mapping


# ---------------------------------------------------------------- 草稿过期


def test_expire_draft_locks_a_mode(db):
    user = make_user(db, "zhang", name="张三")
    invoice = make_invoice(db, user)
    batch = make_batch(db, user, invoice=2731, allowance=1000)
    db.add(
        BatchAllowance(
            batch_id=batch.id,
            kind="travel",
            start_date=NOW.date(),
            end_date=NOW.date(),
            days=1,
            rate_cents=1000,
            amount_cents=1000,
        )
    )
    mapping = lock(db, invoice, batch, 2731, NOW - timedelta(days=1))

    released = maintenance.expire_draft_locks(db, now=NOW)
    assert released == 1
    db.refresh(invoice)
    db.refresh(batch)
    db.refresh(mapping)
    assert invoice.status == "available"
    assert invoice.locked_by_batch_id is None and invoice.lock_expires_at is None
    assert mapping.released_at is not None
    # 汇总重算：发票部分归零，补贴还在，grand 保持三者之和
    assert (batch.invoice_total_cents, batch.allowance_total_cents, batch.grand_total_cents) == (0, 1000, 1000)
    audit_row = db.scalar(select(AuditLog).where(AuditLog.action == "batch.draft_expired"))
    assert audit_row.actor_id == user.id and audit_row.entity_id == batch.id
    assert audit_row.detail["invoice_ids"] == [invoice.id]


def test_expire_draft_locks_red_flushed_invoice_goes_to_held(db):
    """QA-D3 协同：草稿期间被红冲的票过期释放后进 held 等财务处理，绝不回 available；同批正常票照常回 available。"""
    user = make_user(db, "zhang", name="张三")
    normal = make_invoice(db, user)
    flushed = make_invoice(db, user, number="26987654321012345678", red_flushed_at=NOW - timedelta(hours=1))
    batch = make_batch(db, user, invoice=5462)
    normal_mapping = lock(db, normal, batch, 2731, NOW - timedelta(days=1))
    flushed_mapping = lock(db, flushed, batch, 2731, NOW - timedelta(days=1))

    released = maintenance.expire_draft_locks(db, now=NOW)
    assert released == 2
    db.refresh(normal)
    db.refresh(flushed)
    db.refresh(batch)
    assert normal.status == "available"
    assert flushed.status == "held"
    assert flushed.locked_by_batch_id is None and flushed.lock_expires_at is None
    assert flushed.red_flushed_at is not None  # 红冲标记保留，财务放行时仍能识别
    db.refresh(normal_mapping)
    db.refresh(flushed_mapping)
    assert normal_mapping.released_at is not None and flushed_mapping.released_at is not None
    assert (batch.invoice_total_cents, batch.grand_total_cents) == (0, 0)


def test_expire_draft_locks_b2_cell_back_to_missing(db):
    user = make_user(db, "zhang")
    invoice = make_invoice(db, user)
    batch = make_batch(db, user, mode="B2", invoice=2731, allowance=6000, unvouchered=500)
    row = BatchRow(batch_id=batch.id, row_no=1, expense_date=NOW.date(), project="出差", meal_cents=9231)
    db.add(row)
    db.flush()
    cell = BatchCellMatch(
        batch_row_id=row.id,
        category="餐饮",
        amount_cents=9231,
        allowance_cents=6000,
        invoice_cents=2731,
        missing_cents=0,
        unvouchered_cents=500,
        match_method="auto",
    )
    db.add(cell)
    db.commit()
    lock(db, invoice, batch, 2731, NOW - timedelta(hours=1), cell=cell)

    assert maintenance.expire_draft_locks(db, now=NOW) == 1
    db.refresh(cell)
    db.refresh(batch)
    # 格子里发票占的金额转回缺票，格子勾稽不变；批次汇总按格子重算
    assert (cell.invoice_cents, cell.missing_cents) == (0, 2731)
    assert cell.amount_cents == (
        cell.allowance_cents + cell.invoice_cents + cell.missing_cents + cell.unvouchered_cents
    )
    assert (batch.invoice_total_cents, batch.allowance_total_cents) == (0, 6000)
    assert (batch.unvouchered_total_cents, batch.grand_total_cents) == (500, 6500)


def test_unexpired_and_submitted_locks_untouched(db):
    user = make_user(db, "zhang")
    fresh = make_invoice(db, user, number="26987654321012345678")
    submitted = make_invoice(db, user, number="26111111111111111111", status="submitted_locked")
    batch = make_batch(db, user, invoice=5462)
    lock(db, fresh, batch, 2731, NOW + timedelta(days=10))
    submitted.locked_by_batch_id = batch.id
    submitted.lock_expires_at = NOW - timedelta(days=1)  # 已提交的锁不该有过期时间，有也不释放
    db.commit()

    assert maintenance.expire_draft_locks(db, now=NOW) == 0
    db.refresh(fresh)
    db.refresh(submitted)
    assert fresh.status == "draft_locked" and submitted.status == "submitted_locked"


def test_expired_lock_is_not_released_when_its_batch_is_no_longer_draft(db):
    """P0-5：锁已过期，但批次已提交/归档时不释放——发票仍被该批次占用，绑定也不释放。"""
    user = make_user(db, "zhang")
    invoice = make_invoice(db, user)
    batch = make_batch(db, user, invoice=2731)
    mapping = lock(db, invoice, batch, 2731, NOW - timedelta(days=1))
    batch.status = "submitted"  # 提交后锁的过期时间还在，但这张票已随批次提交，不能误解锁
    db.commit()

    assert maintenance.expire_draft_locks(db, now=NOW) == 0
    db.refresh(invoice)
    db.refresh(mapping)
    db.refresh(batch)
    assert invoice.status == "draft_locked"
    assert invoice.locked_by_batch_id == batch.id and invoice.lock_expires_at is not None
    assert mapping.released_at is None
    assert batch.invoice_total_cents == 2731  # 汇总不动
    assert db.scalar(select(AuditLog).where(AuditLog.action == "batch.draft_expired")) is None


def test_expired_lock_is_not_released_when_its_batch_is_archived(db):
    user = make_user(db, "zhang")
    invoice = make_invoice(db, user)
    batch = make_batch(db, user, invoice=2731)
    lock(db, invoice, batch, 2731, NOW - timedelta(days=1))
    batch.status = "archived"
    db.commit()

    assert maintenance.expire_draft_locks(db, now=NOW) == 0
    db.refresh(invoice)
    assert invoice.status == "draft_locked"


# ---------------------------------------------------------------- 输出清理


def test_cleanup_outputs(db, storage):
    user = make_user(db, "zhang")
    batch = make_batch(db, user)
    outputs = storage.root / "outputs" / str(batch.id)
    outputs.mkdir(parents=True)
    (outputs / "old.pdf").write_bytes(b"old")
    (outputs / "new.pdf").write_bytes(b"new")
    for name, generated in [
        ("old.pdf", NOW - timedelta(hours=25)),
        ("new.pdf", NOW - timedelta(hours=1)),
        ("gone.pdf", NOW - timedelta(hours=48)),  # 文件已不在，记录照样删
    ]:
        db.add(
            BatchOutput(
                batch_id=batch.id,
                kind="merged_pdf",
                file_path=f"outputs/{batch.id}/{name}",
                file_sha256="0" * 64,
                params={},
                generated_by=user.id,
                generated_at=generated,
            )
        )
    db.commit()

    removed = maintenance.cleanup_outputs(db, storage, older_than_hours=24, now=NOW)
    assert removed == 2
    assert not (outputs / "old.pdf").exists()
    assert (outputs / "new.pdf").exists()
    remaining = db.scalars(select(BatchOutput)).all()
    assert [row.file_path for row in remaining] == [f"outputs/{batch.id}/new.pdf"]


# ---------------------------------------------------------------- 一致性检查


def test_consistency_check_finds_mismatch(db):
    user = make_user(db, "zhang")
    good = make_invoice(db, user)
    bad = make_invoice(db, user, number="26987654321012345678")
    batch = make_batch(db, user, invoice=5462)
    db.add_all(
        [
            BatchInvoiceMapping(batch_id=batch.id, invoice_id=good.id, allocated_cents=2731, created_by=user.id),
            BatchInvoiceMapping(batch_id=batch.id, invoice_id=bad.id, allocated_cents=1000, created_by=user.id),
            # 已释放的绑定不参与检查
            BatchInvoiceMapping(
                batch_id=batch.id,
                invoice_id=bad.id,
                allocated_cents=1731,
                created_by=user.id,
                released_at=NOW,
            ),
        ]
    )
    db.commit()

    mismatches = maintenance.consistency_check(db)
    assert mismatches == [{"invoice_id": bad.id, "batch_id": batch.id, "allocated_cents": 1000, "total_cents": 2731}]
    audit_row = db.scalar(select(AuditLog).where(AuditLog.action == "consistency.mismatch"))
    assert audit_row.actor_id == user.id and audit_row.entity_id == bad.id


def test_consistency_check_clean(db):
    user = make_user(db, "zhang")
    invoice = make_invoice(db, user)
    batch = make_batch(db, user, invoice=2731)
    db.add(BatchInvoiceMapping(batch_id=batch.id, invoice_id=invoice.id, allocated_cents=2731, created_by=user.id))
    db.commit()
    assert maintenance.consistency_check(db) == []


# ---------------------------------------------------------------- worker 调度


def test_due_maintenance_intervals():
    assert set(due_maintenance({}, 1000.0)) == {"expire_drafts", "cleanup_outputs", "consistency"}
    last = {"expire_drafts": 1000.0, "cleanup_outputs": 1000.0, "consistency": 1000.0}
    assert due_maintenance(last, 1030.0) == []
    assert due_maintenance(last, 1061.0) == ["expire_drafts"]  # 每分钟
    assert set(due_maintenance(last, 1000.0 + 3601)) == {"expire_drafts", "cleanup_outputs"}  # 每小时
    assert set(due_maintenance(last, 1000.0 + 86401)) == {
        "expire_drafts",
        "cleanup_outputs",
        "consistency",
    }  # 每天
