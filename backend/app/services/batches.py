"""报销批次的业务逻辑：创建锁票、B2 配票落库、增删发票和补贴、状态流转。

接口层（api/batches.py、api/outputs.py）只做参数校验和权限判断，这里管规则和事务。
状态流转一律用带条件的 UPDATE（docs/03 第 5 节）：影响行数为 0 说明状态已被
别人改了，本次操作失败。金额一律整数分（R14）。
"""

import csv
import io
import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.audit import audit
from app.core.errors import AppError, forbidden, not_found
from app.models import (
    Batch,
    BatchAllowance,
    BatchCellMatch,
    BatchInvoiceMapping,
    BatchOutput,
    BatchRow,
    Invoice,
    User,
)
from app.models.invoice import CATEGORIES
from app.schemas.batch import (
    AllowanceOut,
    BatchCreate,
    BatchDetail,
    BatchInvoiceOut,
    BatchOutputOut,
    BatchRowOut,
    BatchSummary,
    BatchUpdate,
    CellOut,
    RowIn,
)
from app.schemas.invoice import InvoiceSummary
from app.services import matching, rules

FINANCE_ROLES = ("finance", "admin")
# A 模式补贴归到五大类的哪一类：餐补归餐饮，差旅补贴和住宿节约归其他
ALLOWANCE_CATEGORY = {"meal": "餐饮", "travel": "其他", "lodging_saving": "其他"}
ROW_CATEGORY_FIELDS = matching.ROW_FIELDS
SHANGHAI = ZoneInfo("Asia/Shanghai")


def is_finance(user: User) -> bool:
    return user.role in FINANCE_ROLES


def _now() -> datetime:
    return datetime.now(UTC)


def _lock_expiry(db: Session) -> datetime:
    """草稿锁过期时间：按 draft.lock_days 规则（R4），默认 30 天。"""
    days = rules.get_rule(db, "draft.lock_days").get("days", 30)
    return _now() + timedelta(days=int(days))


def _meal_defaults(db: Session) -> tuple[int, str]:
    rate = rules.get_rule(db, "meal.default_rate").get("cents", 6000)
    strategy = rules.get_rule(db, "meal.default_strategy").get("strategy", "A")
    return int(rate), strategy if strategy in ("A", "B") else "A"


# ---------------------------------------------------------------- 查询与详情


def load_batch(db: Session, batch_id: int) -> Batch:
    batch = db.get(Batch, batch_id)
    if batch is None or batch.deleted_at is not None:
        raise not_found("批次")
    return batch


def load_visible(db: Session, user: User, batch_id: int) -> Batch:
    """本人或财务。"""
    batch = load_batch(db, batch_id)
    if batch.user_id != user.id and not is_finance(user):
        raise forbidden("只能查看自己的批次")
    return batch


def load_own(db: Session, user: User, batch_id: int) -> Batch:
    """只有批次本人能改自己的草稿，财务也不能替员工改。"""
    batch = load_batch(db, batch_id)
    if batch.user_id != user.id:
        raise forbidden("只能操作自己的批次")
    return batch


def _require_draft(batch: Batch) -> None:
    if batch.status != "draft":
        raise AppError("STATE_CONFLICT", "只有草稿状态的批次可以修改", 409)


def _lock_batch(db: Session, batch: Batch) -> Batch:
    """写操作先锁 Batch 行再校验状态，防并发提交/删除与修改竞态（P0-3）。

    with_for_update 写法沿用 services/invoices.py 的先例；SQLite 下该子句
    被忽略、PostgreSQL 下是真行锁。锁后 refresh 拿最新状态与删除标记。
    """
    db.execute(select(Batch.id).where(Batch.id == batch.id).with_for_update())
    db.refresh(batch)
    if batch.deleted_at is not None:
        raise not_found("批次")
    return batch


def list_batches(
    db: Session,
    user: User,
    *,
    status: str | None = None,
    voucher_type: str | None = None,
    source_mode: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    user_id: int | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict:
    """员工只看自己的；财务看全部，加 user_id 看指定人的。日期范围按创建时间。"""
    for value, allowed, label in (
        (status, ("draft", "submitted", "archived"), "状态"),
        (voucher_type, ("simaa", "kingdee"), "单据类型"),
        (source_mode, ("A", "B2"), "来源模式"),
    ):
        if value is not None and value not in allowed:
            raise AppError("VALIDATION_FAILED", f"{label}取值不对，只能是：{'、'.join(allowed)}", 400)
    stmt = select(Batch).options(selectinload(Batch.user)).where(Batch.deleted_at.is_(None))
    if user_id is not None:
        if not is_finance(user) and user_id != user.id:
            raise forbidden("只有财务能查看别人的批次")
        stmt = stmt.where(Batch.user_id == user_id)
    elif not is_finance(user):
        stmt = stmt.where(Batch.user_id == user.id)
    if status:
        stmt = stmt.where(Batch.status == status)
    if voucher_type:
        stmt = stmt.where(Batch.voucher_type == voucher_type)
    if source_mode:
        stmt = stmt.where(Batch.source_mode == source_mode)
    if date_from is not None:
        stmt = stmt.where(Batch.created_at >= datetime.combine(date_from, time.min, tzinfo=SHANGHAI))
    if date_to is not None:
        stmt = stmt.where(Batch.created_at < datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=SHANGHAI))
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    ordered = stmt.order_by(Batch.created_at.desc(), Batch.id.desc())
    batches = list(db.scalars(ordered.offset((page - 1) * page_size).limit(page_size)))
    counts, missing = _batch_aggregates(db, [batch.id for batch in batches])
    return {
        "items": [_summary(batch, counts.get(batch.id, 0), missing.get(batch.id, 0)) for batch in batches],
        "total": total,
    }


def _batch_aggregates(db: Session, batch_ids: list[int]) -> tuple[dict[int, int], dict[int, int]]:
    """一批批次的发票张数（去重）和缺票金额，两个聚合查询一起拿，免得逐行查。"""
    if not batch_ids:
        return {}, {}
    counts = dict(
        db.execute(
            select(BatchInvoiceMapping.batch_id, func.count(func.distinct(BatchInvoiceMapping.invoice_id)))
            .where(BatchInvoiceMapping.batch_id.in_(batch_ids), BatchInvoiceMapping.released_at.is_(None))
            .group_by(BatchInvoiceMapping.batch_id)
        ).all()
    )
    missing = dict(
        db.execute(
            select(BatchRow.batch_id, func.coalesce(func.sum(BatchCellMatch.missing_cents), 0))
            .join(BatchCellMatch, BatchCellMatch.batch_row_id == BatchRow.id)
            .where(BatchRow.batch_id.in_(batch_ids))
            .group_by(BatchRow.batch_id)
        ).all()
    )
    return counts, missing


def _summary(batch: Batch, invoice_count: int, missing_cents: int) -> BatchSummary:
    data = {field: getattr(batch, field) for field in BatchSummary.model_fields if hasattr(batch, field)}
    data["user_name"] = batch.user.name if batch.user else None
    data["invoice_count"] = invoice_count
    data["missing_cents"] = missing_cents
    return BatchSummary(**data)


def active_mappings(db: Session, batch_id: int) -> list[BatchInvoiceMapping]:
    return list(
        db.scalars(
            select(BatchInvoiceMapping)
            .where(BatchInvoiceMapping.batch_id == batch_id, BatchInvoiceMapping.released_at.is_(None))
            .order_by(BatchInvoiceMapping.id)
        )
    )


def batch_rows(db: Session, batch_id: int) -> list[BatchRow]:
    return list(db.scalars(select(BatchRow).where(BatchRow.batch_id == batch_id).order_by(BatchRow.row_no)))


def batch_cells(db: Session, batch_id: int) -> list[tuple[BatchCellMatch, BatchRow]]:
    """格子连同它所在的行，按行号和分类顺序排。"""
    order = {category: index for index, category in enumerate(CATEGORIES)}
    pairs = list(
        db.execute(
            select(BatchCellMatch, BatchRow)
            .join(BatchRow, BatchCellMatch.batch_row_id == BatchRow.id)
            .where(BatchRow.batch_id == batch_id)
        ).all()
    )
    pairs.sort(key=lambda pair: (pair[1].row_no, order.get(pair[0].category, 99)))
    return pairs


def batch_allowances(db: Session, batch_id: int) -> list[BatchAllowance]:
    return list(
        db.scalars(
            select(BatchAllowance)
            .where(BatchAllowance.batch_id == batch_id)
            .order_by(BatchAllowance.start_date, BatchAllowance.id)
        )
    )


def invoice_summary(invoice: Invoice, locked_batch_no: str | None = None) -> InvoiceSummary:
    summary = InvoiceSummary.model_validate(invoice)
    summary.locked_batch_no = locked_batch_no
    return summary


def category_totals(db: Session, batch: Batch) -> dict[str, int]:
    """五大类合计。A：发票按分类加补贴映射；B2：格子的发票+餐补+无票支出（缺票不算）。"""
    totals = {category: 0 for category in CATEGORIES}
    if batch.source_mode == "B2":
        for cell, _row in batch_cells(db, batch.id):
            totals[cell.category] += cell.invoice_cents + cell.allowance_cents + cell.unvouchered_cents
        return totals
    mappings = active_mappings(db, batch.id)
    if mappings:
        categories = dict(
            db.execute(
                select(Invoice.id, Invoice.category).where(Invoice.id.in_([item.invoice_id for item in mappings]))
            ).all()
        )
        for mapping in mappings:
            totals[categories.get(mapping.invoice_id) or "其他"] += mapping.allocated_cents
    for allowance in batch_allowances(db, batch.id):
        totals[ALLOWANCE_CATEGORY[allowance.kind]] += allowance.amount_cents
    return totals


def detail(db: Session, batch: Batch, failed_invoice_ids: list[int] | None = None) -> BatchDetail:
    counts, missing = _batch_aggregates(db, [batch.id])
    base = _summary(batch, counts.get(batch.id, 0), missing.get(batch.id, 0))
    rows = batch_rows(db, batch.id)
    mappings = active_mappings(db, batch.id)
    invoices_by_id: dict[int, Invoice] = {}
    if mappings:
        invoices_by_id = {
            invoice.id: invoice
            for invoice in db.scalars(
                select(Invoice)
                .options(selectinload(Invoice.files), selectinload(Invoice.user))
                .where(Invoice.id.in_([item.invoice_id for item in mappings]))
            )
        }
    allocations_by_cell: dict[int, list[BatchInvoiceMapping]] = {}
    for mapping in mappings:
        if mapping.cell_match_id is not None:
            allocations_by_cell.setdefault(mapping.cell_match_id, []).append(mapping)
    cells = []
    for cell, row in batch_cells(db, batch.id):
        cell_allocations = allocations_by_cell.get(cell.id, [])
        cells.append(
            CellOut(
                id=cell.id,
                row_id=row.id,
                row_no=row.row_no,
                category=cell.category,
                amount_cents=cell.amount_cents,
                allowance_cents=cell.allowance_cents,
                invoice_cents=cell.invoice_cents,
                missing_cents=cell.missing_cents,
                unvouchered_cents=cell.unvouchered_cents,
                match_method=cell.match_method,
                invoice_ids=[item.invoice_id for item in cell_allocations],
                allocations=[
                    {"invoice_id": item.invoice_id, "allocated_cents": item.allocated_cents}
                    for item in cell_allocations
                ],
                date_off=any(
                    _date_off(invoices_by_id.get(item.invoice_id), row.expense_date, batch) for item in cell_allocations
                ),
            )
        )

    # 绑定的发票按开票日期、票号排，和合并 PDF 的顺序一致
    def invoice_sort_key(mapping: BatchInvoiceMapping):
        invoice = invoices_by_id.get(mapping.invoice_id)
        return (
            invoice.issue_date is None if invoice else True,
            invoice.issue_date if invoice else date.max,
            (invoice.invoice_number or "") if invoice else "",
            mapping.id,
        )

    outputs = list(
        db.scalars(
            select(BatchOutput)
            .where(BatchOutput.batch_id == batch.id)
            .order_by(BatchOutput.generated_at.desc(), BatchOutput.id.desc())
        )
    )
    return BatchDetail(
        **base.model_dump(),
        rows=[
            BatchRowOut(
                id=row.id,
                row_no=row.row_no,
                expense_date=row.expense_date,
                project=row.project,
                meal_cents=row.meal_cents,
                lodging_cents=row.lodging_cents,
                fuel_cents=row.fuel_cents,
                transport_cents=row.transport_cents,
                other_cents=row.other_cents,
                note=row.note,
                subtotal_cents=(
                    row.meal_cents + row.lodging_cents + row.fuel_cents + row.transport_cents + row.other_cents
                ),
            )
            for row in rows
        ],
        cells=cells,
        allowances=[AllowanceOut.model_validate(item) for item in batch_allowances(db, batch.id)],
        invoices=[
            BatchInvoiceOut(
                invoice_id=mapping.invoice_id,
                allocated_cents=mapping.allocated_cents,
                cell_match_id=mapping.cell_match_id,
                invoice=invoice_summary(invoices_by_id[mapping.invoice_id], batch.batch_no),
            )
            for mapping in sorted(mappings, key=invoice_sort_key)
            if mapping.invoice_id in invoices_by_id
        ],
        outputs=[BatchOutputOut.model_validate(item) for item in outputs],
        category_totals=category_totals(db, batch),
        failed_invoice_ids=failed_invoice_ids or [],
    )


def _date_off(invoice: Invoice | None, row_date: date, batch: Batch) -> bool:
    if invoice is None or invoice.issue_date is None:
        return True
    if abs((invoice.issue_date - row_date).days) > matching.DATE_OFF_DAYS:
        return True
    if batch.trip_start_date and batch.trip_end_date:
        return not batch.trip_start_date <= invoice.issue_date <= batch.trip_end_date
    return False


def recalc(db: Session, batch: Batch) -> None:
    """重算汇总并写回 batches。缺票不计入总额。

    四个汇总字段必须一起赋值：逐个赋值时中间的查询会触发 autoflush，
    半新半旧的汇总过不了 grand = invoice + allowance + unvouchered 的约束。
    """
    db.flush()
    with db.no_autoflush:
        if batch.source_mode == "B2":
            cells = [cell for cell, _row in batch_cells(db, batch.id)]
            invoice_total = sum(cell.invoice_cents for cell in cells)
            allowance_total = sum(cell.allowance_cents for cell in cells)
            unvouchered_total = sum(cell.unvouchered_cents for cell in cells)
        else:
            invoice_total = sum(item.allocated_cents for item in active_mappings(db, batch.id))
            allowance_total = sum(item.amount_cents for item in batch_allowances(db, batch.id))
            unvouchered_total = 0
    batch.invoice_total_cents = invoice_total
    batch.allowance_total_cents = allowance_total
    batch.unvouchered_total_cents = unvouchered_total
    batch.grand_total_cents = invoice_total + allowance_total + unvouchered_total


# ---------------------------------------------------------------- 创建与锁票


def _next_batch_no(db: Session, when: datetime) -> tuple[str, int]:
    """BX-YYYYMM-0001：当月序号，含已删除批次（唯一约束不分删没删）。"""
    prefix = f"BX-{when:%Y%m}-"
    latest = db.scalar(select(func.max(Batch.batch_no)).where(Batch.batch_no.like(prefix + "%")))
    seq = 1
    if latest:
        try:
            seq = int(latest.rsplit("-", 1)[1]) + 1
        except (IndexError, ValueError):
            seq = 1
    return f"{prefix}{seq:04d}", seq


def _insert_batch(db: Session, batch: Batch) -> None:
    """插入批次；批次号撞了（两个请求同时算出同一个号）就换下一个号重试。"""
    when = _now()
    batch_no, seq = _next_batch_no(db, when)
    for _attempt in range(20):
        batch.batch_no = batch_no
        try:
            with db.begin_nested():
                db.add(batch)
                db.flush()
            return
        except IntegrityError:
            seq += 1
            batch_no = f"BX-{when:%Y%m}-{seq:04d}"
    raise AppError("STATE_CONFLICT", "批次号生成冲突，请重试", 409)


def _apply_trip(batch: Batch, trip) -> None:
    if trip is None:
        return
    fields = trip.model_fields_set
    if "start_date" in fields:
        batch.trip_start_date = trip.start_date
    if "end_date" in fields:
        batch.trip_end_date = trip.end_date
    if "route" in fields:
        batch.trip_route = trip.route
    if "purpose" in fields:
        batch.trip_purpose = trip.purpose
    if batch.trip_start_date and batch.trip_end_date:
        batch.trip_days = (batch.trip_end_date - batch.trip_start_date).days + 1
    else:
        batch.trip_days = None


def _lock_invoice(db: Session, batch: Batch, invoice_id: int, expiry: datetime) -> bool:
    """条件更新锁一张票：只有本人、可用状态、没被红冲的票能锁上。锁不上返回 False，不抛错。"""
    claimed = db.execute(
        update(Invoice)
        .where(
            Invoice.id == invoice_id,
            Invoice.user_id == batch.user_id,
            Invoice.status == "available",
            Invoice.red_flushed_at.is_(None),
        )
        .values(status="draft_locked", locked_by_batch_id=batch.id, lock_expires_at=expiry, updated_at=_now())
    ).rowcount
    return bool(claimed)


def _release_invoices(db: Session, batch: Batch, invoice_ids: list[int] | None = None) -> None:
    """把本批次锁着的票释放：没被红冲的回可用，被红冲的回 held（不能再被锁进别的批次）。
    invoice_ids 为空表示全部。"""
    stmt = update(Invoice).where(Invoice.locked_by_batch_id == batch.id, Invoice.status == "draft_locked")
    if invoice_ids is not None:
        if not invoice_ids:
            return
        stmt = stmt.where(Invoice.id.in_(invoice_ids))
    db.execute(
        stmt.where(Invoice.red_flushed_at.is_(None)).values(
            status="available", locked_by_batch_id=None, lock_expires_at=None, updated_at=_now()
        )
    )
    db.execute(
        stmt.where(Invoice.red_flushed_at.is_not(None)).values(
            status="held", locked_by_batch_id=None, lock_expires_at=None, updated_at=_now()
        )
    )


def _dedupe(ids: list[int]) -> list[int]:
    seen, out = set(), []
    for item in ids:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def create_batch(db: Session, user: User, body: BatchCreate, ip: str | None = None) -> tuple[Batch, list[int]]:
    rows = list(body.rows)
    if body.paste_text:
        rows = parse_paste_text(body.paste_text)
    if body.source_mode == "A":
        if rows:
            raise AppError("VALIDATION_FAILED", "A 模式不用填明细行，勾选发票和补贴即可", 400)
        if not body.invoice_ids and not body.allowances:
            raise AppError("VALIDATION_FAILED", "至少选一张发票或录一条补贴", 400)
    else:
        if not rows:
            raise AppError("VALIDATION_FAILED", "B2 模式必须有明细行", 400)
        if body.allowances:
            raise AppError("VALIDATION_FAILED", "B2 模式的补贴在明细行里体现，不能再录补贴行", 400)
        _check_rows(rows)
    meal_rate, meal_strategy = body.meal_rate_cents, body.meal_strategy
    if body.source_mode == "B2":
        default_rate, default_strategy = _meal_defaults(db)
        meal_rate = default_rate if meal_rate is None else meal_rate
        meal_strategy = default_strategy if meal_strategy is None else meal_strategy
    batch = Batch(
        user_id=user.id,
        title=body.title,
        source_mode=body.source_mode,
        voucher_type=body.voucher_type,
        status="draft",
        loan_cents=body.loan_cents,
        meal_rate_cents=meal_rate,
        meal_strategy=meal_strategy,
    )
    _apply_trip(batch, body.trip)
    _insert_batch(db, batch)
    failed: list[int] = []
    if body.source_mode == "A":
        for item in body.allowances:
            db.add(_allowance_row(batch.id, item))
        db.flush()
        failed = _add_invoices(db, batch, user, _dedupe(body.invoice_ids))
        if body.invoice_ids and len(failed) == len(_dedupe(body.invoice_ids)) and not body.allowances:
            # 一张都没锁上又没有补贴：整单不生成。显式删掉刚建的批次行，
            # 不靠事务回滚（会话可能和调用方共用，回滚范围不好控制）
            db.execute(delete(BatchAllowance).where(BatchAllowance.batch_id == batch.id))
            db.delete(batch)
            db.commit()
            raise AppError(
                "INVOICE_NOT_AVAILABLE", "所选发票都无法加入，可能已被其他批次占用", 409, {"invoice_ids": failed}
            )
    else:
        db_rows = _insert_rows(db, batch, rows)
        _rebuild_cells(db, batch, user, db_rows, preserve_unvouchered={})
    recalc(db, batch)
    audit(
        db,
        user.id,
        "batch.create",
        "batch",
        batch.id,
        {"batch_no": batch.batch_no, "source_mode": batch.source_mode, "failed_invoice_ids": failed},
        ip,
    )
    db.commit()
    db.refresh(batch)
    return batch, failed


def _allowance_row(batch_id: int, item) -> BatchAllowance:
    return BatchAllowance(
        batch_id=batch_id,
        kind=item.kind,
        start_date=item.start_date,
        end_date=item.end_date,
        place=item.place,
        days=item.days,
        rate_cents=item.rate_cents,
        amount_cents=item.days * item.rate_cents,
    )


def _add_invoices(db: Session, batch: Batch, user: User, invoice_ids: list[int]) -> list[int]:
    """逐张锁票并建绑定，锁不上的进失败清单，其余照常。返回失败清单。"""
    if not invoice_ids:
        return []
    totals = dict(
        db.execute(
            select(Invoice.id, Invoice.total_cents).where(Invoice.id.in_(invoice_ids), Invoice.user_id == batch.user_id)
        ).all()
    )
    already = {item.invoice_id for item in active_mappings(db, batch.id)}
    expiry = _lock_expiry(db)
    failed = []
    for invoice_id in invoice_ids:
        if invoice_id in already:
            continue  # 已经在本批次里，算成功
        total = totals.get(invoice_id)
        if not total or total <= 0 or not _lock_invoice(db, batch, invoice_id, expiry):
            failed.append(invoice_id)
            continue
        db.add(
            BatchInvoiceMapping(
                batch_id=batch.id,
                invoice_id=invoice_id,
                cell_match_id=None,
                allocated_cents=total,
                created_by=user.id,
            )
        )
    db.flush()
    return failed


def _check_rows(rows: list[RowIn]) -> None:
    numbers = [row.row_no for row in rows]
    if len(numbers) != len(set(numbers)):
        raise AppError("VALIDATION_FAILED", "明细行行号不能重复", 400)


def _insert_rows(db: Session, batch: Batch, rows: list[RowIn]) -> list[BatchRow]:
    db_rows = [
        BatchRow(
            batch_id=batch.id,
            row_no=row.row_no,
            expense_date=row.expense_date,
            project=row.project,
            meal_cents=row.meal_cents,
            lodging_cents=row.lodging_cents,
            fuel_cents=row.fuel_cents,
            transport_cents=row.transport_cents,
            other_cents=row.other_cents,
            note=row.note,
        )
        for row in sorted(rows, key=lambda item: item.row_no)
    ]
    db.add_all(db_rows)
    db.flush()
    return db_rows


def _clear_cells(db: Session, batch: Batch) -> dict[tuple[int, str], int]:
    """清掉旧格子并释放本批次锁的票，返回旧的无票支出标记 {(行号, 分类): 金额} 供保留。

    绑定记录保留但置 released_at；cell_match_id 置空，因为旧格子马上要删，
    外键还指着它就删不掉。历史靠审计日志和 released_at 还原。
    """
    preserve = {
        (row.row_no, cell.category): cell.unvouchered_cents
        for cell, row in batch_cells(db, batch.id)
        if cell.unvouchered_cents > 0
    }
    db.execute(
        update(BatchInvoiceMapping)
        .where(BatchInvoiceMapping.batch_id == batch.id, BatchInvoiceMapping.released_at.is_(None))
        .values(released_at=_now(), cell_match_id=None)
    )
    _release_invoices(db, batch)
    row_ids = [row.id for row in batch_rows(db, batch.id)]
    if row_ids:
        db.execute(delete(BatchCellMatch).where(BatchCellMatch.batch_row_id.in_(row_ids)))
    db.flush()
    return preserve


def _rebuild_cells(
    db: Session,
    batch: Batch,
    user: User,
    db_rows: list[BatchRow],
    preserve_unvouchered: dict[tuple[int, str], int],
) -> None:
    """跑配票算法并落库：建格子、锁配上的票、建绑定。调用前旧格子要先清掉、票先释放。"""
    available = list(
        db.scalars(
            select(Invoice).where(
                Invoice.user_id == batch.user_id,
                Invoice.status == "available",
                Invoice.red_flushed_at.is_(None),
                Invoice.category.is_not(None),
                Invoice.total_cents.is_not(None),
                Invoice.total_cents > 0,
            )
        )
    )
    results = matching.match(
        db_rows,
        available,
        meal_rate_cents=batch.meal_rate_cents,
        meal_strategy=batch.meal_strategy,
        trip_start=batch.trip_start_date,
        trip_end=batch.trip_end_date,
    )
    # 先锁票：万一有票在查询和锁定之间被别的批次抢走，它的分配退回缺票，不整单失败
    expiry = _lock_expiry(db)
    matched_ids = _dedupe([alloc.invoice_id for cell in results for alloc in cell.allocations])
    locked = {invoice_id for invoice_id in matched_ids if _lock_invoice(db, batch, invoice_id, expiry)}
    rows_by_no = {row.row_no: row for row in db_rows}
    for result in results:
        allocations = [alloc for alloc in result.allocations if alloc.invoice_id in locked]
        invoice_cents = sum(alloc.allocated_cents for alloc in allocations)
        missing = result.missing_cents + (result.invoice_cents - invoice_cents)
        unvouchered = min(preserve_unvouchered.get((result.row_no, result.category), 0), missing)
        cell = BatchCellMatch(
            batch_row_id=rows_by_no[result.row_no].id,
            category=result.category,
            amount_cents=result.amount_cents,
            allowance_cents=result.allowance_cents,
            invoice_cents=invoice_cents,
            missing_cents=missing - unvouchered,
            unvouchered_cents=unvouchered,
            match_method="auto",
        )
        db.add(cell)
        db.flush()
        for alloc in allocations:
            db.add(
                BatchInvoiceMapping(
                    batch_id=batch.id,
                    invoice_id=alloc.invoice_id,
                    cell_match_id=cell.id,
                    allocated_cents=alloc.allocated_cents,
                    created_by=user.id,
                )
            )
    db.flush()


# ---------------------------------------------------------------- 草稿修改


def update_batch(db: Session, batch: Batch, user: User, body: BatchUpdate, ip: str | None = None) -> Batch:
    _lock_batch(db, batch)
    _require_draft(batch)
    changes: dict = {}
    for field_name in ("title", "voucher_type", "loan_cents", "meal_rate_cents", "meal_strategy"):
        if field_name in body.model_fields_set:
            value = getattr(body, field_name)
            if value is None and field_name in ("title", "voucher_type", "loan_cents"):
                raise AppError("VALIDATION_FAILED", f"{field_name} 不能清空", 400)
            setattr(batch, field_name, value)
            changes[field_name] = value
    if "trip" in body.model_fields_set and body.trip is not None:
        _apply_trip(batch, body.trip)
        changes["trip"] = body.trip.model_dump(mode="json", exclude_unset=True)
    audit(db, user.id, "batch.update", "batch", batch.id, {"changes": changes}, ip)
    db.commit()
    db.refresh(batch)
    return batch


def delete_batch(db: Session, batch: Batch, user: User, ip: str | None = None) -> None:
    _lock_batch(db, batch)
    if batch.status != "draft":
        raise AppError("STATE_CONFLICT", "只有草稿可以删除", 409)
    _release_invoices(db, batch)
    db.execute(
        update(BatchInvoiceMapping)
        .where(BatchInvoiceMapping.batch_id == batch.id, BatchInvoiceMapping.released_at.is_(None))
        .values(released_at=_now())
    )
    batch.deleted_at = _now()
    audit(db, user.id, "batch.delete", "batch", batch.id, {"batch_no": batch.batch_no}, ip)
    db.commit()


def add_invoices(db: Session, batch: Batch, user: User, invoice_ids: list[int], ip: str | None = None) -> list[int]:
    _lock_batch(db, batch)
    _require_draft(batch)
    if batch.source_mode != "A":
        raise AppError("STATE_CONFLICT", "B2 模式通过明细行配票，不能直接追加发票", 409)
    failed = _add_invoices(db, batch, user, _dedupe(invoice_ids))
    recalc(db, batch)
    audit(db, user.id, "batch.invoice_add", "batch", batch.id, {"invoice_ids": invoice_ids, "failed": failed}, ip)
    db.commit()
    db.refresh(batch)
    return failed


def remove_invoice(db: Session, batch: Batch, user: User, invoice_id: int, ip: str | None = None) -> Batch:
    _lock_batch(db, batch)
    _require_draft(batch)
    mappings = [item for item in active_mappings(db, batch.id) if item.invoice_id == invoice_id]
    if not mappings:
        raise not_found("批次中的发票")
    for mapping in mappings:
        if mapping.cell_match_id is not None:
            # B2 移出票：格子的发票金额退回缺票，格子记为人工调整过
            cell = db.get(BatchCellMatch, mapping.cell_match_id)
            if cell is not None:
                cell.invoice_cents -= mapping.allocated_cents
                cell.missing_cents += mapping.allocated_cents
                cell.match_method = "manual"
        mapping.released_at = _now()
    db.flush()
    if not any(item.invoice_id == invoice_id for item in active_mappings(db, batch.id)):
        _release_invoices(db, batch, [invoice_id])
    recalc(db, batch)
    audit(db, user.id, "batch.invoice_remove", "batch", batch.id, {"invoice_id": invoice_id}, ip)
    db.commit()
    db.refresh(batch)
    return batch


def replace_allowances(db: Session, batch: Batch, user: User, allowances, ip: str | None = None) -> Batch:
    _lock_batch(db, batch)
    _require_draft(batch)
    if batch.source_mode != "A":
        raise AppError("STATE_CONFLICT", "B2 模式的补贴在明细行里体现，不能录补贴行", 409)
    db.execute(delete(BatchAllowance).where(BatchAllowance.batch_id == batch.id))
    db.flush()
    for item in allowances:
        db.add(_allowance_row(batch.id, item))
    db.flush()
    recalc(db, batch)
    audit(db, user.id, "batch.allowances_update", "batch", batch.id, {"count": len(allowances)}, ip)
    db.commit()
    db.refresh(batch)
    return batch


def replace_rows(db: Session, batch: Batch, user: User, body, ip: str | None = None) -> Batch:
    """整体替换明细行并重算配票。人工匹配不保留，无票支出标记按（行号, 分类）尽量保留。"""
    _lock_batch(db, batch)
    _require_draft(batch)
    if batch.source_mode != "B2":
        raise AppError("STATE_CONFLICT", "只有 B2 模式有明细行", 409)
    rows = parse_paste_text(body.paste_text) if body.paste_text else list(body.rows)
    if not rows:
        raise AppError("VALIDATION_FAILED", "明细行不能为空", 400)
    _check_rows(rows)
    if body.meal_rate_cents is not None:
        batch.meal_rate_cents = body.meal_rate_cents
    if body.meal_strategy is not None:
        batch.meal_strategy = body.meal_strategy
    preserve = _clear_cells(db, batch)
    db.execute(delete(BatchRow).where(BatchRow.batch_id == batch.id))
    db.flush()
    db_rows = _insert_rows(db, batch, rows)
    _rebuild_cells(db, batch, user, db_rows, preserve)
    recalc(db, batch)
    audit(db, user.id, "batch.rows_update", "batch", batch.id, {"row_count": len(rows)}, ip)
    db.commit()
    db.refresh(batch)
    return batch


def rematch(db: Session, batch: Batch, user: User, ip: str | None = None) -> Batch:
    """重新自动配票：先释放本批次已锁的票，再按当前明细行和餐补快照重算。"""
    _lock_batch(db, batch)
    _require_draft(batch)
    if batch.source_mode != "B2":
        raise AppError("STATE_CONFLICT", "只有 B2 模式需要配票", 409)
    preserve = _clear_cells(db, batch)
    _rebuild_cells(db, batch, user, batch_rows(db, batch.id), preserve)
    recalc(db, batch)
    audit(db, user.id, "batch.match", "batch", batch.id, {}, ip)
    db.commit()
    db.refresh(batch)
    return batch


# ---------------------------------------------------------------- 格子操作


def _load_cell(db: Session, batch: Batch, cell_id: int) -> tuple[BatchCellMatch, BatchRow]:
    pair = db.execute(
        select(BatchCellMatch, BatchRow)
        .join(BatchRow, BatchCellMatch.batch_row_id == BatchRow.id)
        .where(BatchCellMatch.id == cell_id, BatchRow.batch_id == batch.id)
    ).first()
    if pair is None:
        raise not_found("格子")
    return pair[0], pair[1]


def candidates(db: Session, batch: Batch, cell_id: int) -> list[tuple[Invoice, bool, int]]:
    """能换进这个格子的票：本人、同分类、可用或已在本批次。按匹配度排序。

    排序：同额同日 > 同额在出差范围内 > 同额 > 金额接近（再按日期接近）。
    “同额”比的是票面金额和格子需要发票填充的金额。
    """
    cell, row = _load_cell(db, batch, cell_id)
    need = cell.amount_cents - cell.allowance_cents - cell.unvouchered_cents
    bound = {
        item.invoice_id: item.allocated_cents for item in active_mappings(db, batch.id) if item.cell_match_id == cell.id
    }
    invoices = list(
        db.scalars(
            select(Invoice)
            .options(selectinload(Invoice.files), selectinload(Invoice.user))
            .where(
                Invoice.user_id == batch.user_id,
                Invoice.category == cell.category,
                Invoice.total_cents.is_not(None),
                Invoice.total_cents > 0,
                Invoice.red_flushed_at.is_(None),
                (Invoice.status == "available") | (Invoice.locked_by_batch_id == batch.id),
            )
        )
    )

    def rank(invoice: Invoice) -> tuple:
        if invoice.total_cents == need and invoice.issue_date == row.expense_date:
            tier = 0
        elif (
            invoice.total_cents == need
            and batch.trip_start_date
            and batch.trip_end_date
            and invoice.issue_date
            and batch.trip_start_date <= invoice.issue_date <= batch.trip_end_date
        ):
            tier = 1
        elif invoice.total_cents == need:
            tier = 2
        else:
            tier = 3
        distance = abs((invoice.issue_date - row.expense_date).days) if invoice.issue_date else 10**9
        return (tier, abs((invoice.total_cents or 0) - need), distance, invoice.id)

    invoices.sort(key=rank)
    return [(invoice, invoice.id in bound, bound.get(invoice.id, 0)) for invoice in invoices]


def swap(db: Session, batch: Batch, user: User, cell_id: int, invoice_ids: list[int], ip: str | None = None) -> Batch:
    """人工指定格子用哪些票。按给定顺序填满格子需要的发票金额，不够的记缺票。

    草稿态允许大票部分分摊暂存（docs/10 口径 C4），但 submit/archive
    前会硬拦截未全额分摊的票，未分摊余额不会被归档作废。
    """
    _lock_batch(db, batch)
    _require_draft(batch)
    if batch.source_mode != "B2":
        raise AppError("STATE_CONFLICT", "只有 B2 模式有格子可以换票", 409)
    cell, _row = _load_cell(db, batch, cell_id)
    wanted = _dedupe(invoice_ids)
    invoices = {}
    if wanted:
        invoices = {invoice.id: invoice for invoice in db.scalars(select(Invoice).where(Invoice.id.in_(wanted)))}
    unavailable, wrong_category = [], []
    for invoice_id in wanted:
        invoice = invoices.get(invoice_id)
        if (
            invoice is None
            or invoice.user_id != batch.user_id
            or not invoice.total_cents
            or invoice.total_cents <= 0
            or invoice.red_flushed_at is not None
            or not (invoice.status == "available" or invoice.locked_by_batch_id == batch.id)
        ):
            unavailable.append(invoice_id)
        elif invoice.category != cell.category:
            wrong_category.append(invoice_id)
    if wrong_category:
        raise AppError("VALIDATION_FAILED", f"只能换入{cell.category}类的发票", 400, {"invoice_ids": wrong_category})
    if unavailable:
        raise AppError(
            "INVOICE_NOT_AVAILABLE", "部分发票无法使用，可能已被其他批次占用", 409, {"invoice_ids": unavailable}
        )
    need = cell.amount_cents - cell.allowance_cents - cell.unvouchered_cents
    # 每张票在本批次其他格子已分配的金额不能重复用
    used_elsewhere: dict[int, int] = {}
    for mapping in active_mappings(db, batch.id):
        if mapping.cell_match_id != cell.id:
            used_elsewhere[mapping.invoice_id] = used_elsewhere.get(mapping.invoice_id, 0) + mapping.allocated_cents
    allocations: list[tuple[int, int]] = []
    rest = need
    for invoice_id in wanted:
        if rest <= 0:
            break
        capacity = (invoices[invoice_id].total_cents or 0) - used_elsewhere.get(invoice_id, 0)
        take = min(rest, capacity)
        if take > 0:
            allocations.append((invoice_id, take))
            rest -= take
    previously_bound = {item.invoice_id for item in active_mappings(db, batch.id) if item.cell_match_id == cell.id}
    db.execute(
        update(BatchInvoiceMapping)
        .where(
            BatchInvoiceMapping.batch_id == batch.id,
            BatchInvoiceMapping.cell_match_id == cell.id,
            BatchInvoiceMapping.released_at.is_(None),
        )
        .values(released_at=_now())
    )
    expiry = _lock_expiry(db)
    for invoice_id, allocated in allocations:
        if invoices[invoice_id].status == "available" and not _lock_invoice(db, batch, invoice_id, expiry):
            db.rollback()
            raise AppError(
                "INVOICE_NOT_AVAILABLE", "发票刚被其他批次占用，请刷新后重试", 409, {"invoice_ids": [invoice_id]}
            )
        db.add(
            BatchInvoiceMapping(
                batch_id=batch.id,
                invoice_id=invoice_id,
                cell_match_id=cell.id,
                allocated_cents=allocated,
                created_by=user.id,
            )
        )
    db.flush()
    cell.invoice_cents = sum(allocated for _id, allocated in allocations)
    cell.missing_cents = need - cell.invoice_cents
    cell.match_method = "manual"
    # 换出去且不再被本批次任何格子使用的票释放回可用
    still_used = {item.invoice_id for item in active_mappings(db, batch.id)}
    _release_invoices(db, batch, sorted(previously_bound - still_used))
    recalc(db, batch)
    audit(
        db,
        user.id,
        "batch.swap",
        "batch",
        batch.id,
        {"cell_id": cell.id, "invoice_ids": [item[0] for item in allocations]},
        ip,
    )
    db.commit()
    db.refresh(batch)
    return batch


def set_unvouchered(
    db: Session, batch: Batch, user: User, cell_id: int, unvouchered: bool, ip: str | None = None
) -> Batch:
    """缺票和无票支出互转（R6）。标为无票支出后才能提交、归档。"""
    _lock_batch(db, batch)
    _require_draft(batch)
    if batch.source_mode != "B2":
        raise AppError("STATE_CONFLICT", "只有 B2 模式有格子可以标无票支出", 409)
    cell, _row = _load_cell(db, batch, cell_id)
    if unvouchered:
        cell.unvouchered_cents += cell.missing_cents
        cell.missing_cents = 0
    else:
        cell.missing_cents += cell.unvouchered_cents
        cell.unvouchered_cents = 0
    db.flush()
    recalc(db, batch)
    audit(db, user.id, "batch.unvouchered", "batch", batch.id, {"cell_id": cell.id, "unvouchered": unvouchered}, ip)
    db.commit()
    db.refresh(batch)
    return batch


# ---------------------------------------------------------------- 状态流转


def _missing(db: Session, batch: Batch) -> tuple[int, list[int]]:
    cells = [(cell, row) for cell, row in batch_cells(db, batch.id) if cell.missing_cents > 0]
    return sum(cell.missing_cents for cell, _row in cells), [cell.id for cell, _row in cells]


def _check_missing(db: Session, batch: Batch, action: str) -> None:
    missing, cell_ids = _missing(db, batch)
    if missing > 0:
        raise AppError(
            "MISSING_INVOICES",
            f"还有缺票未处理，不能{action}；补上发票或标为无票支出后再试",
            409,
            {"missing_cents": missing, "cell_ids": cell_ids},
        )


def _check_fully_allocated(db: Session, batch: Batch, action: str) -> None:
    """口径 C4：被本批次锁定的每张票，分摊额之和必须等于票面金额。

    草稿态允许 swap 大票部分分摊暂存；提交/归档前硬拦截，避免多余
    金额归档作废、且与每日一致性检查口径一致。
    """
    rows = db.execute(
        select(
            BatchInvoiceMapping.invoice_id,
            func.sum(BatchInvoiceMapping.allocated_cents),
            Invoice.total_cents,
        )
        .join(Invoice, Invoice.id == BatchInvoiceMapping.invoice_id)
        .where(
            BatchInvoiceMapping.batch_id == batch.id,
            BatchInvoiceMapping.released_at.is_(None),
        )
        .group_by(BatchInvoiceMapping.invoice_id, Invoice.total_cents)
    ).all()
    unallocated = [
        {
            "invoice_id": invoice_id,
            "allocated_cents": int(allocated),
            "total_cents": total,
            "diff_cents": (total or 0) - int(allocated),
        }
        for invoice_id, allocated, total in rows
        if total is None or int(allocated) != total
    ]
    if unallocated:
        raise AppError(
            "INVOICE_NOT_FULLY_ALLOCATED",
            f"有发票未全额分摊，不能{action}；把未分摊余额配到格子或移出该发票后再试",
            409,
            {"invoice_ids": [item["invoice_id"] for item in unallocated], "unallocated": unallocated},
        )


def _check_not_red_flushed(db: Session, batch: Batch, action: str) -> None:
    """批次里有被红冲的发票时，不能提交也不能归档。红冲可能发生在锁票之后，
    所以这里按有效映射逐张核对，而不是只在锁票时拦。"""
    red_flushed_ids = list(
        db.scalars(
            select(Invoice.id)
            .distinct()
            .join(BatchInvoiceMapping, BatchInvoiceMapping.invoice_id == Invoice.id)
            .where(
                BatchInvoiceMapping.batch_id == batch.id,
                BatchInvoiceMapping.released_at.is_(None),
                Invoice.red_flushed_at.is_not(None),
            )
            .order_by(Invoice.id)
        )
    )
    if red_flushed_ids:
        raise AppError(
            "RED_FLUSHED_INVOICE",
            f"批次里有发票已被红冲，不能{action}",
            409,
            {"invoice_ids": red_flushed_ids},
        )


def _check_submittable(db: Session, batch: Batch, action: str) -> None:
    """提交/归档前统一校验：无缺票、非 0 元、发票全额分摊、没有被红冲的发票。

    缺票检查必须在 0 元检查之前：B2 全部格子缺票时 grand_total_cents
    为 0，若先查 0 元会错报 EMPTY_BATCH，掩盖真正的缺票问题。
    无缺票的 0 元批次（A 模式空批次、B2 全零明细）仍报 EMPTY_BATCH。
    """
    recalc(db, batch)
    _check_missing(db, batch, action)
    if batch.grand_total_cents <= 0:
        raise AppError("EMPTY_BATCH", f"批次金额为 0，不能{action}", 409)
    _check_fully_allocated(db, batch, action)
    _check_not_red_flushed(db, batch, action)


def _transition_batch(db: Session, batch: Batch, from_status: str, values: dict) -> None:
    claimed = db.execute(
        update(Batch)
        .where(Batch.id == batch.id, Batch.status == from_status, Batch.deleted_at.is_(None))
        .values(**values, updated_at=_now())
    ).rowcount
    if not claimed:
        db.rollback()
        raise AppError("STATE_CONFLICT", "批次状态已变化，请刷新后重试", 409)
    db.refresh(batch)


def _transition_invoices(db: Session, batch: Batch, from_status: str, values: dict) -> None:
    db.execute(
        update(Invoice)
        .where(Invoice.locked_by_batch_id == batch.id, Invoice.status == from_status)
        .values(**values, updated_at=_now())
    )


def submit(db: Session, batch: Batch, user: User, ip: str | None = None) -> Batch:
    _lock_batch(db, batch)
    if batch.status == "submitted":
        return batch  # 幂等：已经提交了直接成功
    if batch.status != "draft":
        raise AppError("STATE_CONFLICT", "已归档的批次不能提交", 409)
    _check_submittable(db, batch, "提交")
    _transition_batch(
        db,
        batch,
        "draft",
        {
            "status": "submitted",
            "submitted_at": _now(),
            "submitted_by": user.id,
            "returned_at": None,
            "returned_by": None,
            "return_reason": None,
        },
    )
    _transition_invoices(db, batch, "draft_locked", {"status": "submitted_locked", "lock_expires_at": None})
    audit(db, user.id, "batch.submit", "batch", batch.id, {"batch_no": batch.batch_no}, ip)
    db.commit()
    db.refresh(batch)
    return batch


def withdraw(db: Session, batch: Batch, user: User, ip: str | None = None) -> Batch:
    _lock_batch(db, batch)
    if batch.status == "draft":
        return batch  # 幂等：已撤回（目标状态达成）直接成功，不重复审计
    if batch.status != "submitted":
        raise AppError("STATE_CONFLICT", "只有已提交的批次可以撤回", 409)
    _transition_batch(db, batch, "submitted", {"status": "draft", "submitted_at": None, "submitted_by": None})
    _transition_invoices(db, batch, "submitted_locked", {"status": "draft_locked", "lock_expires_at": _lock_expiry(db)})
    audit(db, user.id, "batch.withdraw", "batch", batch.id, {"batch_no": batch.batch_no}, ip)
    db.commit()
    db.refresh(batch)
    return batch


def return_batch(db: Session, batch: Batch, user: User, reason: str, ip: str | None = None) -> Batch:
    _lock_batch(db, batch)
    if batch.status == "draft":
        return batch  # 幂等：已退回直接成功，不重复审计
    if batch.status != "submitted":
        raise AppError("STATE_CONFLICT", "只有已提交的批次可以退回", 409)
    _transition_batch(
        db,
        batch,
        "submitted",
        {
            "status": "draft",
            "submitted_at": None,
            "submitted_by": None,
            "returned_at": _now(),
            "returned_by": user.id,
            "return_reason": reason,
        },
    )
    _transition_invoices(db, batch, "submitted_locked", {"status": "draft_locked", "lock_expires_at": _lock_expiry(db)})
    audit(db, user.id, "batch.return", "batch", batch.id, {"batch_no": batch.batch_no, "reason": reason}, ip)
    db.commit()
    db.refresh(batch)
    return batch


def archive(db: Session, batch: Batch, user: User, ip: str | None = None) -> Batch:
    _lock_batch(db, batch)
    if batch.status == "archived":
        return batch  # 幂等
    if batch.status != "submitted":
        raise AppError("STATE_CONFLICT", "只有已提交的批次可以归档", 409)
    _check_submittable(db, batch, "归档")
    _transition_batch(db, batch, "submitted", {"status": "archived", "archived_at": _now(), "archived_by": user.id})
    _transition_invoices(
        db,
        batch,
        "submitted_locked",
        {"status": "reimbursed", "lock_expires_at": None, "reimbursed_at": _now()},
    )
    audit(db, user.id, "batch.archive", "batch", batch.id, {"batch_no": batch.batch_no}, ip)
    db.commit()
    db.refresh(batch)
    return batch


def unarchive(db: Session, batch: Batch, user: User, reason: str, ip: str | None = None) -> Batch:
    _lock_batch(db, batch)
    if batch.status == "submitted":
        return batch  # 幂等：已撤销归档直接成功，不重复审计
    if batch.status != "archived":
        raise AppError("STATE_CONFLICT", "只有已归档的批次可以撤销归档", 409)
    _transition_batch(db, batch, "archived", {"status": "submitted", "archived_at": None, "archived_by": None})
    _transition_invoices(
        db, batch, "reimbursed", {"status": "submitted_locked", "lock_expires_at": None, "reimbursed_at": None}
    )
    audit(db, user.id, "batch.unarchive", "batch", batch.id, {"batch_no": batch.batch_no, "reason": reason}, ip)
    db.commit()
    db.refresh(batch)
    return batch


# ---------------------------------------------------------------- 粘贴解析

_DATE_PATTERNS = (
    re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$"),
    re.compile(r"^(\d{4})年(\d{1,2})月(\d{1,2})日?$"),
)
_HEADER_WORDS = ("日期", "项目", "餐饮", "住宿", "加油", "交通", "其他", "备注", "序号", "小计")


def parse_paste_text(text: str) -> list[RowIn]:
    """解析从 Excel 粘贴的明细表：TSV 或 CSV，列为 日期 项目 餐饮 住宿 加油 交通 其他。

    金额按元写，转成整数分；表头行跳过；最前面带序号列、最后带备注列也能认。
    """
    rows: list[RowIn] = []
    last_project = ""
    for line_no, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        cells = _split_line(raw)
        if _is_header(cells):
            continue
        # 序号列：第一格是纯数字、第二格是日期时，序号丢掉，行号按顺序重编
        if len(cells) >= 2 and cells[0].isdigit() and _parse_date(cells[1]) is not None:
            cells = cells[1:]
        if len(cells) < 2:
            raise _paste_error(line_no, "列数不够，至少要有日期和项目")
        expense_date = _parse_date(cells[0])
        if expense_date is None:
            raise _paste_error(line_no, f"日期看不懂：{cells[0]}")
        project = cells[1].strip() or last_project or "未填写项目"
        last_project = project
        amounts = []
        for index in range(5):
            value = cells[2 + index] if len(cells) > 2 + index else ""
            amounts.append(_parse_yuan(value, line_no))
        note = None
        if len(cells) > 7:
            extra = cells[7].strip()
            # 第 8 列是数字多半是小计列，忽略；是文字就当备注
            if extra and _try_yuan(extra) is None:
                note = extra[:255]
        rows.append(
            RowIn(
                row_no=len(rows) + 1,
                expense_date=expense_date,
                project=project[:64],
                meal_cents=amounts[0],
                lodging_cents=amounts[1],
                fuel_cents=amounts[2],
                transport_cents=amounts[3],
                other_cents=amounts[4],
                note=note,
            )
        )
    if not rows:
        raise AppError("VALIDATION_FAILED", "粘贴内容里没有明细行", 400)
    return rows


def _split_line(raw: str) -> list[str]:
    if "\t" in raw:
        return [cell.strip() for cell in raw.split("\t")]
    return [cell.strip() for cell in next(csv.reader(io.StringIO(raw)))]


def _is_header(cells: list[str]) -> bool:
    joined = "".join(cells)
    return _parse_date(cells[0]) is None and any(word in joined for word in _HEADER_WORDS)


def _parse_date(value: str) -> date | None:
    value = value.strip()
    for pattern in _DATE_PATTERNS:
        matched = pattern.match(value)
        if matched:
            try:
                return date(int(matched[1]), int(matched[2]), int(matched[3]))
            except ValueError:
                return None
    return None


def _try_yuan(value: str) -> int | None:
    cleaned = value.strip().replace(",", "").replace("¥", "").replace("￥", "").replace("元", "")
    if cleaned in ("", "-", "—"):
        return 0
    try:
        cents = Decimal(cleaned) * 100
    except InvalidOperation:
        return None
    if cents != cents.to_integral_value():
        return None  # 金额最多两位小数
    return int(cents)


def _parse_yuan(value: str, line_no: int) -> int:
    cents = _try_yuan(value)
    if cents is None:
        raise _paste_error(line_no, f"金额看不懂：{value}")
    if cents < 0:
        raise _paste_error(line_no, "金额不能是负数")
    return cents


def _paste_error(line_no: int, message: str) -> AppError:
    return AppError(
        "VALIDATION_FAILED", f"粘贴内容第 {line_no} 行有问题：{message}", 400, {"line": line_no, "error": message}
    )
