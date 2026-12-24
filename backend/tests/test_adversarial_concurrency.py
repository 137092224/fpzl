"""AI-4 对抗测试：真实多线程 + 独立 PostgreSQL 会话的并发压测。

与既有单测的区别：不用 conftest 里「接口和测试共用一个会话」的 client，
每个线程自己开 sessionmaker 会话、自己提交/回滚，靠 PostgreSQL 的行锁与
条件更新仲裁，和生产环境两个请求同时到达是同一条路径。

覆盖 docs/07 两处明确标注「真并发未测」的条目：
1. 两个标签页同时选同一张可用发票，只有一个成功，另一个收到明确 409，
   不出现 500（未捕获异常）或脏数据（两条有效绑定 / 孤儿空批次）。
2. batches.submit() 与 maintenance.expire_draft_locks() 真实并发：
   零死锁，且绝不把已提交发票误解锁回 available；两种合法结局
   （提交赢 / 过期释放赢）都必须全有或全无，不许三张票状态混杂。

每个线程都设 lock_timeout：真死锁时以异常失败并报出原因，而不是挂死套件。
测试库必须用专属库（ZPT_TEST_DB=zpt_test_ai4），conftest 每例 TRUNCATE。
"""

import itertools
import threading
import time
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import sessionmaker

from app.core.errors import AppError
from app.models import AuditLog, Batch, BatchInvoiceMapping, Invoice, User
from app.schemas.batch import BatchCreate
from app.services import batches, maintenance
from tests.conftest import make_user

_counter = itertools.count(1)
JOIN_TIMEOUT = 30  # 秒；超过还没结束按死锁/挂死处理，直接判失败


def make_invoice(db, user, *, total=10000, status="available", **overrides) -> Invoice:
    number = f"26{next(_counter):018d}"
    invoice = Invoice(
        user_id=user.id,
        status=status,
        parse_method="direct",
        layout_type="esh_pdf",
        invoice_type="数电票普票",
        invoice_number=number,
        fingerprint=f"ELEC:{number}",
        seller_name="测试乙有限公司",
        buyer_name="测试甲有限公司",
        buyer_kind="company",
        issue_date=date(2026, 9, 14),
        amount_cents=total,
        tax_cents=0,
        total_cents=total,
        category="交通",
        category_source="manual",
        extra={},
    )
    for key, value in overrides.items():
        setattr(invoice, key, value)
    db.add(invoice)
    db.commit()
    return invoice


def run_threads(workers: list) -> list[dict]:
    """同时放行所有线程（Barrier 对齐起跑），收集每人的结局。

    结局三类：ok（返回值）、app_error（业务拒绝，带 code/status）、
    error（未捕获异常——在接口层就是 500，本文件里任何一例出现都判失败）。
    """
    barrier = threading.Barrier(len(workers))
    outcomes: list[dict] = [{} for _ in workers]

    def runner(index, work):
        try:
            barrier.wait(timeout=JOIN_TIMEOUT)
            outcomes[index] = {"kind": "ok", "value": work()}
        except AppError as exc:
            outcomes[index] = {"kind": "app_error", "code": exc.code, "status": exc.status, "detail": exc.detail}
        except BaseException as exc:  # noqa: BLE001 - QA 要把任何未捕获异常都暴露出来
            outcomes[index] = {"kind": "error", "error": f"{type(exc).__name__}: {exc}"}

    threads = [threading.Thread(target=runner, args=(i, work), daemon=True) for i, work in enumerate(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=JOIN_TIMEOUT)
    assert not any(thread.is_alive() for thread in threads), "有线程超过 30 秒未结束，疑似死锁"
    return outcomes


def fresh_session(engine):
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    # 死锁/长等待在 10 秒内以异常暴露，而不是让套件无限挂着
    session.execute(text("SET LOCAL lock_timeout = '10s'"))
    session.execute(text("SET LOCAL statement_timeout = '20s'"))
    return session


# ---------------------------------------------------------------- 抢同一张票


def test_two_threads_grabbing_same_invoice_exactly_one_wins(db, engine):
    """双线程同时 create_batch 抢同一张可用票，连跑 10 轮。

    每轮断言：恰好一个成功、一个 INVOICE_NOT_AVAILABLE 409、零未捕获异常；
    库里恰好一个批次、一条有效绑定（分摊=票面）、票 draft_locked 且
    locked_by 指向赢家批次；输家不留空草稿、不记 batch.create 审计。
    """
    user = make_user(db, "racer", name="抢票人")
    user_id = user.id
    db.rollback()  # 释放 setup 会话的事务，线程只看已提交数据

    for round_no in range(10):
        invoice = make_invoice(db, user)
        invoice_id = invoice.id
        db.rollback()

        def grab(title, invoice_id=invoice_id):
            def work():
                with fresh_session(engine) as session:
                    actor = session.get(User, user_id)
                    body = BatchCreate(source_mode="A", title=title, voucher_type="simaa", invoice_ids=[invoice_id])
                    batch, failed = batches.create_batch(session, actor, body)
                    assert failed == []
                    return batch.id

            return work

        outcomes = run_threads([grab(f"抢票甲-{round_no}"), grab(f"抢票乙-{round_no}")])
        kinds = sorted(outcome["kind"] for outcome in outcomes)
        assert kinds == ["app_error", "ok"], f"第 {round_no} 轮结局不对：{outcomes}"
        loser = next(outcome for outcome in outcomes if outcome["kind"] == "app_error")
        assert (loser["code"], loser["status"]) == ("INVOICE_NOT_AVAILABLE", 409), outcomes
        assert loser["detail"]["invoice_ids"] == [invoice_id]
        winner_batch_id = next(outcome["value"] for outcome in outcomes if outcome["kind"] == "ok")

        with fresh_session(engine) as check:
            row = check.get(Invoice, invoice_id)
            assert row.status == "draft_locked" and row.locked_by_batch_id == winner_batch_id
            active = list(
                check.scalars(
                    select(BatchInvoiceMapping).where(
                        BatchInvoiceMapping.invoice_id == invoice_id,
                        BatchInvoiceMapping.released_at.is_(None),
                    )
                )
            )
            assert len(active) == 1
            assert active[0].batch_id == winner_batch_id and active[0].allocated_cents == row.total_cents
            # 输家建的批次行必须被清掉：本轮标题只剩赢家一个批次
            round_batches = list(check.scalars(select(Batch).where(Batch.title.like(f"抢票%-{round_no}"))))
            assert [batch.id for batch in round_batches] == [winner_batch_id]
            creates = check.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.action == "batch.create", AuditLog.entity_id == winner_batch_id)
            )
            assert creates == 1


def test_eight_threads_grabbing_same_invoice_exactly_one_wins(db, engine):
    """加压版：8 个线程同一瞬间抢同一张票，仍须恰好一个成功、七个 409。

    同时压批次号生成（_insert_batch 的唯一约束重试）：8 个并发插入算出
    同一个 BX 号时靠 savepoint 重试换号，不许冒 IntegrityError 变成 500。
    """
    user = make_user(db, "racer8", name="八人抢票")
    invoice = make_invoice(db, user)
    user_id, invoice_id = user.id, invoice.id
    db.rollback()

    def grab(index):
        def work():
            with fresh_session(engine) as session:
                actor = session.get(User, user_id)
                body = BatchCreate(
                    source_mode="A", title=f"八抢-{index}", voucher_type="simaa", invoice_ids=[invoice_id]
                )
                batch, failed = batches.create_batch(session, actor, body)
                assert failed == []
                return batch.id

        return work

    outcomes = run_threads([grab(i) for i in range(8)])
    assert [outcome["kind"] for outcome in outcomes].count("ok") == 1, outcomes
    losers = [outcome for outcome in outcomes if outcome["kind"] != "ok"]
    assert len(losers) == 7
    assert all(
        o["kind"] == "app_error" and o["code"] == "INVOICE_NOT_AVAILABLE" and o["status"] == 409 for o in losers
    ), outcomes

    winner_batch_id = next(outcome["value"] for outcome in outcomes if outcome["kind"] == "ok")
    with fresh_session(engine) as check:
        row = check.get(Invoice, invoice_id)
        assert row.status == "draft_locked" and row.locked_by_batch_id == winner_batch_id
        assert check.scalar(select(func.count()).select_from(Batch)) == 1  # 七个输家不留空草稿
        active = list(
            check.scalars(
                select(BatchInvoiceMapping).where(
                    BatchInvoiceMapping.invoice_id == invoice_id,
                    BatchInvoiceMapping.released_at.is_(None),
                )
            )
        )
        assert len(active) == 1 and active[0].allocated_cents == row.total_cents


# ------------------------------------------------------- 提交 vs 过期释放


def _expired_draft(db, user, round_no: int, invoice_count: int = 3) -> tuple[int, list[int]]:
    """一个草稿批次锁着 invoice_count 张票，锁已过期（等 maintenance 释放）。"""
    past = datetime.now(UTC) - timedelta(days=1)
    batch = Batch(
        batch_no=f"BX-AI4-RACE-{round_no:03d}",
        user_id=user.id,
        title=f"过期竞态-{round_no}",
        source_mode="A",
        voucher_type="simaa",
        status="draft",
        invoice_total_cents=10000 * invoice_count,
        allowance_total_cents=0,
        unvouchered_total_cents=0,
        grand_total_cents=10000 * invoice_count,
    )
    db.add(batch)
    db.flush()
    invoice_ids = []
    for _ in range(invoice_count):
        invoice = make_invoice(
            db,
            user,
            status="draft_locked",
            locked_by_batch_id=batch.id,
            lock_expires_at=past,
        )
        db.add(
            BatchInvoiceMapping(
                batch_id=batch.id,
                invoice_id=invoice.id,
                cell_match_id=None,
                allocated_cents=10000,
                created_by=user.id,
            )
        )
        invoice_ids.append(invoice.id)
    db.commit()
    return batch.id, invoice_ids


def test_submit_vs_expire_draft_locks_never_unlocks_submitted(db, engine):
    """submit 与 expire_draft_locks 真并发，12 轮（同时起跑 + 交替偏置起跑）。

    合法结局只有两种，且必须全有或全无：
    A. 提交赢：批次 submitted，三张票 submitted_locked（过期释放返回 0，
       事后再跑一次 expire 仍是 0——已提交票绝不被误解锁回 available）；
    B. 释放赢：三张票 available、绑定全部 released、批次汇总归零，
       提交方收到 EMPTY_BATCH 409（不是 500、不是半提交）。
    任何一轮出现未捕获异常、死锁超时、三张票状态混杂，都判失败。
    """
    user = make_user(db, "submitter", name="提交人")
    user_id = user.id
    db.rollback()
    seen = {"submit_won": 0, "expire_won": 0}

    for round_no in range(12):
        batch_id, invoice_ids = _expired_draft(db, user, round_no)
        db.rollback()
        # 前 8 轮严格同时起跑；后 4 轮交替给一方 50ms 先手，
        # 保证两种结局都被真实走到，而不是只测到调度器偏爱的那一种
        submit_delay = 0.05 if round_no in (9, 11) else 0.0
        expire_delay = 0.05 if round_no in (8, 10) else 0.0

        def do_submit(submit_delay=submit_delay, batch_id=batch_id):
            if submit_delay:
                time.sleep(submit_delay)
            with fresh_session(engine) as session:
                actor = session.get(User, user_id)
                batch = session.get(Batch, batch_id)
                batches.submit(session, batch, actor)
                return "submitted"

        def do_expire(expire_delay=expire_delay):
            if expire_delay:
                time.sleep(expire_delay)
            with fresh_session(engine) as session:
                return maintenance.expire_draft_locks(session)

        submit_outcome, expire_outcome = run_threads([do_submit, do_expire])
        assert submit_outcome["kind"] != "error", f"第 {round_no} 轮 submit 未捕获异常：{submit_outcome}"
        assert expire_outcome["kind"] == "ok", f"第 {round_no} 轮 expire 异常：{expire_outcome}"

        with fresh_session(engine) as check:
            batch = check.get(Batch, batch_id)
            invoices = [check.get(Invoice, invoice_id) for invoice_id in invoice_ids]
            mappings = list(check.scalars(select(BatchInvoiceMapping).where(BatchInvoiceMapping.batch_id == batch_id)))
            audits = list(
                check.scalars(
                    select(AuditLog.action).where(AuditLog.entity_type == "batch", AuditLog.entity_id == batch_id)
                )
            )
            if submit_outcome["kind"] == "ok":
                seen["submit_won"] += 1
                assert expire_outcome["value"] == 0, f"第 {round_no} 轮：提交已赢，expire 还释放了票"
                assert batch.status == "submitted" and batch.grand_total_cents == 30000
                assert all(inv.status == "submitted_locked" for inv in invoices)
                assert all(inv.locked_by_batch_id == batch_id and inv.lock_expires_at is None for inv in invoices)
                assert all(mapping.released_at is None for mapping in mappings)
                assert audits.count("batch.submit") == 1 and "batch.draft_expired" not in audits
                # 事后再跑过期释放：已提交票绝不回 available
                with fresh_session(engine) as again:
                    assert maintenance.expire_draft_locks(again) == 0
                check.expire_all()
                assert all(check.get(Invoice, i).status == "submitted_locked" for i in invoice_ids)
            else:
                seen["expire_won"] += 1
                assert (submit_outcome["code"], submit_outcome["status"]) == ("EMPTY_BATCH", 409), submit_outcome
                assert expire_outcome["value"] == len(invoice_ids)
                assert batch.status == "draft"
                assert (batch.invoice_total_cents, batch.grand_total_cents) == (0, 0)
                assert all(inv.status == "available" for inv in invoices)
                assert all(inv.locked_by_batch_id is None and inv.lock_expires_at is None for inv in invoices)
                assert all(mapping.released_at is not None for mapping in mappings)
                assert audits.count("batch.draft_expired") == 1 and "batch.submit" not in audits

    # 偏置轮次必须把两种结局都逼出来，否则这条测试只测了一半竞态
    assert seen["submit_won"] > 0 and seen["expire_won"] > 0, seen


def test_concurrent_double_submit_is_idempotent_with_one_audit(db, engine):
    """同一批次两线程同时提交：都成功（幂等），但只记一条 batch.submit 审计，
    票只流转一次到 submitted_locked，不出现状态冲突 409 或重复审计。"""
    user = make_user(db, "twice", name="双击提交")
    invoice = make_invoice(db, user)
    batch = Batch(
        batch_no="BX-AI4-DOUBLE-001",
        user_id=user.id,
        title="双击提交",
        source_mode="A",
        voucher_type="simaa",
        status="draft",
        invoice_total_cents=10000,
        allowance_total_cents=0,
        unvouchered_total_cents=0,
        grand_total_cents=10000,
    )
    db.add(batch)
    db.flush()
    invoice.status = "draft_locked"
    invoice.locked_by_batch_id = batch.id
    invoice.lock_expires_at = datetime.now(UTC) + timedelta(days=30)
    db.add(
        BatchInvoiceMapping(
            batch_id=batch.id, invoice_id=invoice.id, cell_match_id=None, allocated_cents=10000, created_by=user.id
        )
    )
    db.commit()
    user_id, batch_id, invoice_id = user.id, batch.id, invoice.id
    db.rollback()

    def do_submit():
        with fresh_session(engine) as session:
            actor = session.get(User, user_id)
            row = session.get(Batch, batch_id)
            batches.submit(session, row, actor)
            return row.status

    outcomes = run_threads([do_submit, do_submit])
    assert outcomes == [{"kind": "ok", "value": "submitted"}] * 2, outcomes
    with fresh_session(engine) as check:
        assert check.get(Batch, batch_id).status == "submitted"
        assert check.get(Invoice, invoice_id).status == "submitted_locked"
        submits = check.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "batch.submit", AuditLog.entity_id == batch_id)
        )
        assert submits == 1
