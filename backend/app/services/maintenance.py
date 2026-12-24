"""后台维护任务和历史发票导入。worker 按间隔调用（见 app/worker/loop.py）：

  - expire_draft_locks：每分钟。草稿锁过期（R4）的发票释放回可用，批次汇总重算，记审计
  - cleanup_outputs：每小时。24 小时前的临时输出文件和记录删掉（不计配额，本来就不计）
  - consistency_check：每天。有效绑定的分摊额之和应等于票面价税合计，不一致告警并记审计

这三个函数自己提交事务，worker 只管按时叫。import_history 是历史已报销发票的
xlsx 导入（docs/03 第 7 节）：写成已归档记录、保留指纹，上线前报过的票再上传会被拦住。
"""

import io
import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from openpyxl import load_workbook
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import audit
from app.core.errors import AppError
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
from app.parsing.common import parse_date
from app.schemas.invoice import InvoiceFields
from app.services import rules
from app.services.invoice_checks import OTHER_CATEGORY, judge_buyer, make_fingerprint
from app.storage.local import LocalStorage

log = logging.getLogger(__name__)


# ---------------------------------------------------------------- 草稿过期


def expire_draft_locks(db: Session, now: datetime | None = None) -> int:
    """释放已过期的草稿锁，返回释放的发票张数。

    发票回 available（已被红冲的回 held，见 QA-D3）、清锁定字段；对应的有效绑定记 released_at；B2 格子里这张票
    占的金额转回缺票；受影响批次的汇总按剩下的绑定/补贴/格子重算，保持
    grand = invoice + allowance + unvouchered 的约束成立。每个批次记一条
    batch.draft_expired 审计，操作人记批次主人。
    """
    now = now or datetime.now(UTC)
    # 并发安全，锁序统一为 Batch → Invoice（与 AI-1 batches.py 一致）：
    # 先无锁查出过期候选，按 batch_id 升序逐批锁 Batch 行（SKIP LOCKED：正被提交方
    # 占用的批次整批跳过，下次再来），校验 batch.status == "draft" 后再锁并释放该批
    # 下仍处于过期 draft_locked 状态的发票。先锁 Invoice 再锁 Batch 会和提交方形成
    # AB-BA 死锁，这里绝不这么做。提交/归档的批次哪怕锁已过期，对应的票也不在这里
    # 释放，避免把已提交/已归档的发票误解锁回 available。
    candidate_rows = db.execute(
        select(Invoice.id, Invoice.locked_by_batch_id).where(
            Invoice.status == "draft_locked",
            Invoice.lock_expires_at.is_not(None),
            Invoice.lock_expires_at <= now,
        )
    ).all()
    if not candidate_rows:
        return 0
    by_batch: dict[int | None, list[int]] = {}
    for invoice_id, batch_id in candidate_rows:
        by_batch.setdefault(batch_id, []).append(invoice_id)

    def _lock_expired(invoice_ids: list[int], batch_id: int | None) -> list[Invoice]:
        """锁住这批里仍处于过期 draft_locked 状态的发票（ORDER BY id，SKIP LOCKED）。"""
        if not invoice_ids:
            return []
        owner_filter = (
            Invoice.locked_by_batch_id.is_(None) if batch_id is None else (Invoice.locked_by_batch_id == batch_id)
        )
        return list(
            db.scalars(
                select(Invoice)
                .where(
                    Invoice.id.in_(invoice_ids),
                    owner_filter,
                    Invoice.status == "draft_locked",
                    Invoice.lock_expires_at.is_not(None),
                    Invoice.lock_expires_at <= now,
                )
                .order_by(Invoice.id)
                .with_for_update(skip_locked=True)
            )
        )

    expired: list[Invoice] = []
    for batch_id in sorted(b for b in by_batch if b is not None):
        batch = db.execute(
            select(Batch).where(Batch.id == batch_id).with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if batch is None or batch.status != "draft":
            continue
        expired.extend(_lock_expired(by_batch[batch_id], batch_id))
    expired.extend(_lock_expired(by_batch.get(None, []), None))  # locked_by_batch_id 为空的孤立过期票单独释放
    if not expired:
        return 0
    expired_by_batch: dict[int, list[Invoice]] = {}
    for invoice in expired:
        if invoice.locked_by_batch_id is not None:
            expired_by_batch.setdefault(invoice.locked_by_batch_id, []).append(invoice)
    for invoice in expired:
        mappings = db.scalars(
            select(BatchInvoiceMapping).where(
                BatchInvoiceMapping.invoice_id == invoice.id,
                BatchInvoiceMapping.released_at.is_(None),
            )
        )
        for mapping in mappings:
            mapping.released_at = now
            if mapping.cell_match_id is not None:
                _release_cell(db, mapping)
        # QA-D3 协同：草稿期间被红冲的票释放后进 held 等财务处理，绝不回 available 被再次锁票报销
        invoice.status = "held" if invoice.red_flushed_at is not None else "available"
        invoice.locked_by_batch_id = None
        invoice.lock_expires_at = None
    db.flush()
    for batch_id, invoices in expired_by_batch.items():
        batch = db.get(Batch, batch_id)
        if batch is None:
            continue
        _recalc_batch_totals(db, batch)
        audit(
            db,
            batch.user_id,
            "batch.draft_expired",
            "batch",
            batch.id,
            {"invoice_ids": [invoice.id for invoice in invoices], "count": len(invoices)},
        )
    db.commit()
    log.info("释放过期草稿锁 %d 张发票", len(expired))
    return len(expired)


def _release_cell(db: Session, mapping: BatchInvoiceMapping) -> None:
    """B2 格子：这张票分摊的金额从发票部分转回缺票，格子的勾稽（四部分之和）不变。"""
    cell = db.get(BatchCellMatch, mapping.cell_match_id)
    if cell is None:
        return
    moved = min(cell.invoice_cents, mapping.allocated_cents)
    cell.invoice_cents -= moved
    cell.missing_cents += moved


def _recalc_batch_totals(db: Session, batch: Batch) -> None:
    """最小重算（不依赖批次服务）：发票合计取有效绑定分摊之和（A、B2 都成立，
    B2 的格子已在释放时同步）；补贴/无票支出 A 模式取补贴行，B2 取格子。

    先把三个数都算完再一起赋值：中途查询触发的自动 flush 若只写了其中一个，
    会撞上 grand = 三者之和的表约束。
    """
    invoice_total = (
        db.scalar(
            select(func.coalesce(func.sum(BatchInvoiceMapping.allocated_cents), 0)).where(
                BatchInvoiceMapping.batch_id == batch.id,
                BatchInvoiceMapping.released_at.is_(None),
            )
        )
        or 0
    )
    if batch.source_mode == "B2":
        allowance_total, unvouchered_total = db.execute(
            select(
                func.coalesce(func.sum(BatchCellMatch.allowance_cents), 0),
                func.coalesce(func.sum(BatchCellMatch.unvouchered_cents), 0),
            )
            .join(BatchRow, BatchCellMatch.batch_row_id == BatchRow.id)
            .where(BatchRow.batch_id == batch.id)
        ).one()
    else:
        allowance_total = (
            db.scalar(
                select(func.coalesce(func.sum(BatchAllowance.amount_cents), 0)).where(
                    BatchAllowance.batch_id == batch.id
                )
            )
            or 0
        )
        unvouchered_total = 0
    batch.invoice_total_cents = int(invoice_total)
    batch.allowance_total_cents = int(allowance_total or 0)
    batch.unvouchered_total_cents = int(unvouchered_total or 0)
    batch.grand_total_cents = batch.invoice_total_cents + batch.allowance_total_cents + batch.unvouchered_total_cents


# ---------------------------------------------------------------- 临时输出清理


def cleanup_outputs(
    db: Session, storage: LocalStorage, older_than_hours: float = 24, now: datetime | None = None
) -> int:
    """删掉生成超过 older_than_hours 小时的临时输出（记录和文件），返回删除的记录数。

    文件在 storage 的 outputs/ 下，batch_outputs.file_path 存相对 storage_root 的路径；
    文件已经不在了也照样删记录。输出文件不计配额，清理不涉及配额。
    """
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(hours=older_than_hours)
    stale = list(db.scalars(select(BatchOutput).where(BatchOutput.generated_at < cutoff)))
    if not stale:
        return 0
    for row in stale:
        # 文件路径相对 storage_root（outputs/<批次号>/<随机名>）。优先用存储层的
        # delete_output（带路径穿越检查）；没有这个方法时自己删，但只删 outputs/ 下的
        try:
            delete_output = getattr(storage, "delete_output", None)
            if delete_output is not None:
                delete_output(row.file_path)
            else:
                path = (storage.root / row.file_path).resolve()
                if path.is_relative_to((storage.root / "outputs").resolve()):
                    path.unlink(missing_ok=True)
        except Exception:
            log.exception("清理临时输出文件 %s 失败，记录照常删除", row.file_path)
    for row in stale:
        db.delete(row)
    db.commit()
    log.info("清理临时输出 %d 个", len(stale))
    return len(stale)


# ---------------------------------------------------------------- 一致性检查


def consistency_check(db: Session) -> list[dict]:
    """每张有有效绑定的发票，分摊额之和应等于票面价税合计。

    不一致的返回 [{invoice_id, batch_id, allocated_cents, total_cents}]，
    逐条 log.warning 并记 consistency.mismatch 审计（操作人记发票主人）。
    """
    rows = db.execute(
        select(
            BatchInvoiceMapping.invoice_id,
            BatchInvoiceMapping.batch_id,
            func.sum(BatchInvoiceMapping.allocated_cents),
            Invoice.total_cents,
            Invoice.user_id,
        )
        .join(Invoice, Invoice.id == BatchInvoiceMapping.invoice_id)
        .where(BatchInvoiceMapping.released_at.is_(None))
        .group_by(
            BatchInvoiceMapping.invoice_id,
            BatchInvoiceMapping.batch_id,
            Invoice.total_cents,
            Invoice.user_id,
        )
    ).all()
    mismatches = []
    for invoice_id, batch_id, allocated, total, owner_id in rows:
        if total is not None and allocated == total:
            continue
        item = {
            "invoice_id": invoice_id,
            "batch_id": batch_id,
            "allocated_cents": int(allocated),
            "total_cents": total,
        }
        mismatches.append(item)
        log.warning(
            "一致性检查不一致：发票 %s 在批次 %s 的分摊额合计 %s 分，票面价税合计 %s 分",
            invoice_id,
            batch_id,
            allocated,
            total,
        )
        audit(db, owner_id, "consistency.mismatch", "invoice", invoice_id, item)
    if mismatches:
        db.commit()
    return mismatches


# ---------------------------------------------------------------- 历史发票导入

# xlsx 表头别名（中文）。表头含“分”的金额列按分读，否则按元转分
HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "invoice_number": ("发票号码", "数电票号码", "发票号", "票号", "号码"),
    "invoice_code": ("发票代码", "代码"),
    "seller_name": ("销方名称", "销售方名称", "销方", "销售方"),
    "seller_tax_no": ("销方税号", "销售方税号", "销方纳税人识别号", "销售方纳税人识别号"),
    "buyer_name": ("购买方名称", "购方名称", "购买方", "购方"),
    "buyer_tax_no": ("购买方税号", "购方税号", "购买方纳税人识别号", "购方纳税人识别号"),
    "issue_date": ("开票日期", "日期"),
    "amount": ("金额", "合计金额", "不含税金额"),
    "tax": ("税额", "合计税额"),
    "total": ("价税合计", "价税合计金额", "合计", "总金额"),
    "category": ("分类", "费用分类", "类别"),
    "username": ("报销人账号", "报销账号", "报销人", "账号", "用户名"),
}
_MONEY_FIELDS = ("amount", "tax", "total")


@dataclass
class HistoryRow:
    row_no: int  # Excel 里的行号（表头是第 1 行），报错时对得上原表
    values: dict = field(default_factory=dict)  # 归一化后的字段：金额已转分，日期是 date
    errors: list[str] = field(default_factory=list)


def parse_history_xlsx(data: bytes) -> list[HistoryRow]:
    """解析历史发票 xlsx，只做格式层面的归一化和校验，不碰数据库。

    缺发票号码列、文件不是 xlsx 时抛 AppError(400)。空行跳过。
    """
    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise AppError("VALIDATION_FAILED", "文件不是能读的 xlsx，请检查后重新上传", 400) from exc
    try:
        sheet = workbook.active
        rows = list(sheet.iter_rows(values_only=True))
    finally:
        workbook.close()
    if not rows:
        raise AppError("VALIDATION_FAILED", "xlsx 里没有内容", 400)
    columns = _map_columns(rows[0])
    if "invoice_number" not in columns:
        raise AppError("VALIDATION_FAILED", "xlsx 缺少“发票号码”列，无法导入", 400)
    parsed = []
    for index, cells in enumerate(rows[1:], start=2):
        if cells is None or all(cell is None or str(cell).strip() == "" for cell in cells):
            continue
        parsed.append(_parse_row(index, cells, columns))
    return parsed


def _map_columns(header: tuple) -> dict[str, tuple[int, bool]]:
    """表头 → {字段: （列号， 是否按分）}。表头里的空格和括号注释忽略，含“分”的金额列按分。"""
    alias_to_field = {alias: name for name, aliases in HEADER_ALIASES.items() for alias in aliases}
    columns: dict[str, tuple[int, bool]] = {}
    for index, cell in enumerate(header):
        raw = str(cell or "").strip()
        if not raw:
            continue
        normalized = raw.replace(" ", "").replace("　", "")
        for bracket in ("（", "("):
            normalized = normalized.split(bracket)[0]
        name = alias_to_field.get(normalized)
        if name and name not in columns:
            columns[name] = (index, name in _MONEY_FIELDS and "分" in raw)
    return columns


def _parse_row(row_no: int, cells: tuple, columns: dict[str, tuple[int, bool]]) -> HistoryRow:
    row = HistoryRow(row_no=row_no)
    raw: dict[str, object] = {}
    for name, (index, in_cents) in columns.items():
        cell = cells[index] if index < len(cells) else None
        if name in _MONEY_FIELDS:
            row.values[f"{name}_cents"] = _money_cents(cell, in_cents, row)
        else:
            raw[name] = cell
    row.values["invoice_number"] = _cell_text(raw.get("invoice_number"), 32)
    row.values["invoice_code"] = _cell_text(raw.get("invoice_code"), 12)
    row.values["seller_name"] = _cell_text(raw.get("seller_name"), 128)
    row.values["seller_tax_no"] = _cell_text(raw.get("seller_tax_no"), 20)
    row.values["buyer_name"] = _cell_text(raw.get("buyer_name"), 128)
    row.values["buyer_tax_no"] = _cell_text(raw.get("buyer_tax_no"), 20)
    row.values["category"] = _cell_text(raw.get("category"), 8)
    row.values["username"] = _cell_text(raw.get("username"), 64)
    row.values["issue_date"] = _cell_date(raw.get("issue_date"), row)
    _validate_row(row)
    return row


def _cell_text(cell, limit: int) -> str | None:
    if cell is None:
        return None
    if isinstance(cell, float) and cell.is_integer():
        cell = int(cell)  # 票号被 Excel 存成数字时别带上 .0
    text = str(cell).strip()
    return text[:limit] or None


def _cell_date(cell, row: HistoryRow) -> date | None:
    if cell is None or (isinstance(cell, str) and not cell.strip()):
        return None
    if isinstance(cell, datetime):
        return cell.date()
    if isinstance(cell, date):
        return cell
    parsed = parse_date(str(cell))
    if parsed is None:
        row.errors.append(f"开票日期读不懂：{cell}")
    return parsed


def _money_cents(cell, in_cents: bool, row: HistoryRow) -> int | None:
    if cell is None or (isinstance(cell, str) and not cell.strip()):
        return None
    try:
        value = Decimal(str(cell).replace(",", "").replace("¥", "").strip())
    except InvalidOperation:
        row.errors.append(f"金额读不懂：{cell}")
        return None
    cents = value if in_cents else value * 100
    return int(cents.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _validate_row(row: HistoryRow) -> None:
    values = row.values
    number = values.get("invoice_number")
    if not number:
        row.errors.append("发票号码缺失")
    elif make_fingerprint(number, values.get("invoice_code")) is None:
        row.errors.append("发票号码位数不对，或旧式发票缺少发票代码")
    amount, tax, total = values.get("amount_cents"), values.get("tax_cents"), values.get("total_cents")
    if amount is not None and amount < 0:
        row.errors.append("金额是负数")
    if tax is not None and tax < 0:
        row.errors.append("税额是负数")
    if amount is None and tax is None and total is None:
        row.errors.append("金额、税额、价税合计都没有")
    elif amount is not None and tax is not None and total is not None and amount + tax != total:
        row.errors.append("金额加税额不等于价税合计")
    elif total is not None and total <= 0:
        row.errors.append("价税合计必须大于零")
    # 缺哪项补哪项：只有价税合计时按税额 0 记（历史清单常常只有这一列）
    if total is None and amount is not None:
        values["tax_cents"] = tax or 0
        values["total_cents"] = amount + values["tax_cents"]
    elif amount is None and total is not None:
        values["tax_cents"] = tax or 0
        values["amount_cents"] = total - values["tax_cents"]
        if values["amount_cents"] < 0:
            row.errors.append("税额大于价税合计")
    elif tax is None and amount is not None and total is not None:
        values["tax_cents"] = total - amount
        if values["tax_cents"] < 0:
            row.errors.append("金额大于价税合计")


def import_history(
    db: Session,
    data: bytes,
    *,
    preview: bool,
    user_id: int | None,
    actor_id: int,
    ip: str | None = None,
) -> dict:
    """历史已报销发票导入。preview 只解析校验不入库；正式导入写 status=reimbursed 的记录。

    归属：给了 user_id 全部归该用户；否则按每行的“报销人账号”找人，找不到该行算 invalid。
    已存在指纹（库里有、或本表里重复出现）的行跳过，计 duplicates。无文件，不扣配额。
    """
    rows = parse_history_xlsx(data)
    fixed_user = None
    if user_id is not None:
        fixed_user = db.get(User, user_id)
        if fixed_user is None:
            raise AppError("NOT_FOUND", "指定的报销人不存在", 404)
    owners = _resolve_owners(db, rows, fixed_user)
    fingerprints = {
        row.row_no: make_fingerprint(row.values.get("invoice_number"), row.values.get("invoice_code")) for row in rows
    }
    existing = set(
        db.scalars(
            select(Invoice.fingerprint).where(Invoice.fingerprint.in_([fp for fp in fingerprints.values() if fp]))
        )
    )
    duplicate_numbers: list[str] = []
    seen: set[str] = set()
    for row in rows:
        fingerprint = fingerprints[row.row_no]
        if fingerprint and (fingerprint in existing or fingerprint in seen):
            duplicate_numbers.append(row.values["invoice_number"])
        elif fingerprint:
            seen.add(fingerprint)
    invalid = [row for row in rows if row.errors]
    if preview:
        return {
            "preview": True,
            "total": len(rows),
            "valid": len(rows) - len(invalid),
            "invalid": len(invalid),
            "duplicates": duplicate_numbers,
            "duplicates_count": len(duplicate_numbers),
            "rows": [_preview_row(row) for row in rows[:20]],
            "errors": [{"row": row.row_no, "error": "；".join(row.errors)} for row in invalid],
        }
    company = rules.get_rule(db, "company.info")
    now = datetime.now(UTC)
    imported = duplicates = 0
    duplicate_imported: list[str] = []
    seen.clear()
    for row in rows:
        if row.errors:
            continue
        fingerprint = fingerprints[row.row_no]
        if fingerprint in existing or fingerprint in seen:
            duplicates += 1
            duplicate_imported.append(row.values["invoice_number"])
            continue
        seen.add(fingerprint)
        owner = owners[row.row_no]
        values = row.values
        category = values.get("category")
        fields = InvoiceFields(
            invoice_number=values.get("invoice_number"),
            invoice_code=values.get("invoice_code"),
            buyer_name=values.get("buyer_name"),
            buyer_tax_no=values.get("buyer_tax_no"),
        )
        invoice = Invoice(
            user_id=owner.id,
            status="reimbursed",
            parse_method="manual",
            layout_type="history",
            invoice_number=values.get("invoice_number"),
            invoice_code=values.get("invoice_code"),
            fingerprint=fingerprint,
            seller_name=values.get("seller_name"),
            seller_tax_no=values.get("seller_tax_no"),
            buyer_name=values.get("buyer_name"),
            buyer_tax_no=values.get("buyer_tax_no"),
            buyer_kind=judge_buyer(fields, owner.name, company),
            issue_date=values.get("issue_date"),
            amount_cents=values.get("amount_cents"),
            tax_cents=values.get("tax_cents"),
            total_cents=values.get("total_cents"),
            extra={"history_import": True, "source_row": row.row_no},
            category=category if category in CATEGORIES else OTHER_CATEGORY,
            category_source="manual" if category in CATEGORIES else "default",
            reimbursed_at=now,
        )
        try:
            with db.begin_nested():
                db.add(invoice)
                db.flush()
        except IntegrityError:  # 并发导入同一张票，唯一约束兜底
            duplicates += 1
            duplicate_imported.append(row.values["invoice_number"])
            continue
        imported += 1
    audit(
        db,
        actor_id,
        "admin.history_import",
        "history_import",
        0,
        {"total": len(rows), "imported": imported, "duplicates": duplicates, "invalid": len(invalid)},
        ip,
    )
    db.commit()
    return {
        "preview": False,
        "total": len(rows),
        "imported": imported,
        "duplicates": duplicate_imported,
        "duplicates_count": duplicates,
        "invalid": len(invalid),
        "errors": [{"row": row.row_no, "error": "；".join(row.errors)} for row in invalid],
    }


def _resolve_owners(db: Session, rows: list[HistoryRow], fixed_user: User | None) -> dict[int, User]:
    """每行归谁。找不到报销人账号的行加一条 error（算 invalid），不入库。"""
    if fixed_user is not None:
        return {row.row_no: fixed_user for row in rows}
    usernames = {row.values["username"].lower() for row in rows if row.values.get("username")}
    users = (
        {user.username.lower(): user for user in db.scalars(select(User).where(User.username.in_(usernames)))}
        if usernames
        else {}
    )
    owners = {}
    for row in rows:
        username = row.values.get("username")
        owner = users.get(username.lower()) if username else None
        if owner is None:
            row.errors.append(f"报销人账号不存在：{username}" if username else "缺少报销人账号")
        else:
            owners[row.row_no] = owner
    return owners


def _preview_row(row: HistoryRow) -> dict:
    values = dict(row.values)
    if isinstance(values.get("issue_date"), date):
        values["issue_date"] = values["issue_date"].isoformat()
    return {"row": row.row_no, **values, "errors": list(row.errors)}
