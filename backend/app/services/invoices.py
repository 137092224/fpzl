"""发票池里对单张发票的操作：改分类和备注、复核（R3、R11、R16）、删除（R18）、相似票查询。
接口层只做参数校验和权限判断，这里管业务规则和事务。"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.audit import audit
from app.core.errors import AppError
from app.models import BatchInvoiceMapping, ImportItem, Invoice, InvoiceItem, User
from app.schemas.invoice import InvoiceFields, ReviewRequest
from app.services import rules
from app.services.invoice_checks import OTHER_CATEGORY, categorize, check_invoice, judge_buyer, make_fingerprint
from app.storage.local import LocalStorage, StorageError

log = logging.getLogger(__name__)

EDITABLE = ("available", "pending_review", "held")  # 被报销单占用、已提交、已归档的票不能改
DELETABLE = EDITABLE  # 另外要求从没被任何批次用过（R18）
SIMILAR_DAYS = 30  # “日期相近”指开票日期相差在这个天数以内


def similar_reimbursed(
    db: Session,
    *,
    seller_tax_no: str | None,
    total_cents: int | None,
    issue_date,
    exclude_id: int | None = None,
    limit: int = 5,
    only_user_id: int | None = None,
) -> list[Invoice]:
    """销方、金额相同，开票日期相近，并且已经报销的发票。第三层软预警和“相似票”接口共用。

    only_user_id 给定时只查这个人自己的票（QA-D2：普通员工看相似票不能看到
    其他员工的姓名/票号/备注）；财务核对跨人重复报销时传 None 查全公司。"""
    if not seller_tax_no or total_cents is None or issue_date is None:
        return []
    window = timedelta(days=SIMILAR_DAYS)
    stmt = select(Invoice).where(
        Invoice.seller_tax_no == seller_tax_no,
        Invoice.total_cents == total_cents,
        Invoice.status == "reimbursed",
        Invoice.issue_date.between(issue_date - window, issue_date + window),
    )
    if exclude_id is not None:
        stmt = stmt.where(Invoice.id != exclude_id)
    if only_user_id is not None:
        stmt = stmt.where(Invoice.user_id == only_user_id)
    return list(db.scalars(stmt.order_by(Invoice.issue_date).limit(limit)))


def update_fields(db: Session, invoice: Invoice, actor: User, changes: dict, ip: str | None = None) -> Invoice:
    """改分类、备注；财务和管理员还能改抬头类型，用来放行抬头异常的票（R11）。"""
    _lock(db, invoice)
    if invoice.status not in EDITABLE:
        raise AppError("STATE_CONFLICT", "被报销单占用或已归档的发票不能修改", 409)
    before = {key: getattr(invoice, key) for key in changes}
    if "category" in changes:
        invoice.category = changes["category"]
        invoice.category_source = "manual"
    if "remark" in changes:
        invoice.remark = changes["remark"]
    if "buyer_kind" in changes:
        # 口径 C6：被红冲的票（red_flushed_at 非空）禁止通过改抬头从 held 放回 available，
        # 前端也不展示放行按钮；只能由财务另外处理
        if (
            invoice.red_flushed_at is not None
            and invoice.status == "held"
            and changes["buyer_kind"] in ("company", "self")
        ):
            raise AppError("STATE_CONFLICT", "该发票已被红冲，不能通过修改抬头放回可用", 409)
        invoice.buyer_kind = changes["buyer_kind"]
        if invoice.status == "held" and changes["buyer_kind"] in ("company", "self"):
            invoice.status = "available"
    audit(db, actor.id, "invoice.update", "invoice", invoice.id, {"before": before, "after": changes}, ip)
    db.commit()
    db.refresh(invoice)
    return invoice


def review(db: Session, invoice: Invoice, actor: User, body: ReviewRequest, ip: str | None = None) -> Invoice:
    """待复核的票：按交回的票面内容重新做全部校验，通过了才转为可用（R3）。"""
    fields: InvoiceFields = body.fields
    checks = check_invoice(fields, datetime.now().date())
    if not checks.ok:
        raise AppError("VALIDATION_FAILED", "还有问题没解决，不能转为可用", 400, {"problems": checks.problems})

    # 非增值税票按类型+票号做指纹；万一还是算不出就沿用原指纹，绝不把 None 写进 fingerprint（NOT NULL 列）
    fingerprint = (
        make_fingerprint(fields.invoice_number, fields.invoice_code, fields.invoice_type) or invoice.fingerprint
    )
    if fingerprint != invoice.fingerprint:  # 人工填上了票号，指纹按票号重算
        clash = db.scalar(select(Invoice.id).where(Invoice.fingerprint == fingerprint, Invoice.id != invoice.id))
        if clash is not None:
            raise AppError("STATE_CONFLICT", "这个票号的发票已经在池里，不能重复", 409)

    # 状态流转用带条件的更新：两个地方同时复核，只有一个能成功
    claimed = db.execute(
        update(Invoice)
        .where(Invoice.id == invoice.id, Invoice.status == "pending_review")
        .values(reviewed_by=actor.id, reviewed_at=datetime.now(UTC))
    ).rowcount
    if not claimed:
        raise AppError("STATE_CONFLICT", "这张发票已经被处理过了，请刷新后查看", 409)

    owner = db.get(User, invoice.user_id)
    if body.category:
        category, source = body.category, "manual"
    else:
        category, source = categorize(fields.items, rules.get_rule(db, "category.map"))
    buyer_kind = judge_buyer(fields, owner.name if owner else None, rules.get_rule(db, "company.info"))
    hold_other_titles = rules.get_rule(db, "buyer.other_policy").get("action", "hold") == "hold"

    invoice.invoice_type = fields.invoice_type
    invoice.invoice_number = fields.invoice_number
    invoice.invoice_code = fields.invoice_code
    invoice.seller_name = fields.seller_name
    invoice.seller_tax_no = fields.seller_tax_no
    invoice.buyer_name = fields.buyer_name
    invoice.buyer_tax_no = fields.buyer_tax_no
    invoice.issue_date = fields.issue_date
    invoice.amount_cents = fields.amount_cents
    invoice.tax_cents = fields.tax_cents
    invoice.total_cents = fields.amount_cents + fields.tax_cents
    invoice.total_in_words = fields.total_in_words
    invoice.fingerprint = fingerprint
    invoice.category = category or OTHER_CATEGORY
    invoice.category_source = source or "default"
    invoice.buyer_kind = buyer_kind
    invoice.status = "held" if buyer_kind == "other" and hold_other_titles else "available"
    drop = ("printed_total_cents", "needs_manual_entry")
    extra = {key: value for key, value in fields.extra.items() if key not in drop}
    extra["review_problems"] = []
    extra["review_warnings"] = checks.warnings
    suspects = similar_reimbursed(
        db,
        seller_tax_no=fields.seller_tax_no,
        total_cents=fields.total_cents,
        issue_date=fields.issue_date,
        exclude_id=invoice.id,
    )
    if suspects:
        extra["suspect_duplicate"] = [{"invoice_id": s.id, "issue_date": s.issue_date.isoformat()} for s in suspects]
    invoice.extra = extra

    invoice.items.clear()
    db.flush()  # 先把旧明细行删掉，再写新行，不然新旧行的 (invoice_id, line_no) 唯一约束会冲突
    invoice.items = [
        InvoiceItem(
            line_no=line_no,
            name=item.name,
            tax_category=item.tax_category,
            tax_code=item.tax_code,
            spec=item.spec,
            quantity=item.quantity,
            unit_price=item.unit_price,
            amount_cents=item.amount_cents,
            tax_rate=item.tax_rate,
            tax_cents=item.tax_cents,
            total_cents=item.amount_cents + item.tax_cents,
            extra=item.extra,
        )
        for line_no, item in enumerate(fields.items, 1)
    ]
    audit(
        db, actor.id, "invoice.review", "invoice", invoice.id, {"status": invoice.status, "buyer_kind": buyer_kind}, ip
    )
    db.commit()
    db.refresh(invoice)
    return invoice


def remove(db: Session, invoice: Invoice, actor: User, storage: LocalStorage, ip: str | None = None) -> None:
    """删票：连同文件一起删、释放空间、记审计（R18）。被任何批次用过的票不能删。"""
    _lock(db, invoice)
    used = db.scalar(
        select(func.count()).select_from(BatchInvoiceMapping).where(BatchInvoiceMapping.invoice_id == invoice.id)
    )
    if used or invoice.locked_by_batch_id is not None or invoice.status not in DELETABLE:
        raise AppError("STATE_CONFLICT", "这张发票已被报销单使用过，不能删除", 409)
    freed = sum(f.file_size_bytes for f in invoice.files)
    paths = [f.file_path for f in invoice.files]
    detail = {
        "invoice_number": invoice.invoice_number,
        "total_cents": invoice.total_cents,
        "owner_id": invoice.user_id,
        "file_count": len(paths),
    }
    invoice_id = invoice.id
    # 导入记录要留着（它说明这个文件当时导入过），只是不再指向这张票
    db.execute(update(ImportItem).where(ImportItem.invoice_id == invoice_id).values(invoice_id=None))
    db.delete(invoice)  # 文件记录和明细行随发票一起删
    db.execute(
        update(User)
        .where(User.id == detail["owner_id"])
        .values(storage_used_bytes=func.greatest(0, User.storage_used_bytes - freed), updated_at=func.now())
    )
    audit(db, actor.id, "invoice.delete", "invoice", invoice_id, detail, ip)
    db.commit()  # 先提交再删文件：万一删文件失败，最多留下没人引用的文件，不会出现记录在、文件没了
    for path in paths:
        try:
            storage.delete(path)
        except StorageError:
            log.exception("发票 %s 的文件 %s 没删掉", invoice_id, path)


def _lock(db: Session, invoice: Invoice) -> None:
    """锁住这一行再判断状态，和别的标签页、批次的操作排队进行。"""
    db.execute(select(Invoice.id).where(Invoice.id == invoice.id).with_for_update())
    db.refresh(invoice)
