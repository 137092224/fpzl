"""发票池接口：列表、详情、原件下载、改分类和备注、复核、删除、相似票。
业务规则在 services/invoices.py，这里只做参数校验和权限判断。"""

from datetime import date
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import selectinload

from app.api.deps import DB, CurrentUser, Page, PageSize, is_finance, paginate
from app.audit import client_ip
from app.core.errors import AppError, forbidden, not_found
from app.models import Batch, Invoice, InvoiceItem, User
from app.models.invoice import INVOICE_STATUSES
from app.parsing.common import image_type
from app.schemas.common import PageResult
from app.schemas.invoice import InvoiceDetail, InvoiceStatusCounts, InvoiceSummary, InvoiceUpdate, ReviewRequest
from app.services import invoices as service
from app.storage.deps import get_storage
from app.storage.local import LocalStorage
from app.utils.text import escape_like

router = APIRouter(prefix="/invoices", tags=["发票"])
Storage = Annotated[LocalStorage, Depends(get_storage)]

MEDIA_TYPES = {
    "pdf": "application/pdf",
    "xml": "application/xml",
    "ofd": "application/ofd",
    "image": "application/octet-stream",
}
SORTABLE = ("created_at", "issue_date", "total_cents", "seller_name", "invoice_number")


def load_invoice(db, user: User, invoice_id: int) -> Invoice:
    """本人或财务。财务和管理员能看所有人的。"""
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise not_found("发票")
    if invoice.user_id != user.id and not is_finance(user):
        raise forbidden("只能查看自己的发票")
    return invoice


def visible_to(user: User, user_id: int | None) -> list:
    """谁能看哪些票，列表和汇总共用这一条规则。
    员工只能看自己的；财务和管理员默认看所有人的，指定了 user_id 就只看这个人的。
    口径 C2：普通员工传 user_id == 自己时放行（与 batches.py 一致），仅传他人时 403。"""
    if user_id is not None:
        if not is_finance(user) and user_id != user.id:
            raise forbidden("只有财务能查看别人的发票")
        return [Invoice.user_id == user_id]
    if not is_finance(user):
        return [Invoice.user_id == user.id]
    return []


@router.get("")
def list_invoices(
    db: DB,
    user: CurrentUser,
    q: str | None = None,
    status: str | None = None,
    category: str | None = None,
    buyer_kind: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    user_id: int | None = None,
    sort: str = "-created_at",
    page: Page = 1,
    page_size: PageSize = 50,
) -> PageResult[InvoiceSummary]:
    key, _, direction = sort.lstrip("-").partition(":")
    descending = sort.startswith("-") or direction == "desc"
    if key not in SORTABLE or direction not in ("", "asc", "desc"):
        raise AppError(
            "VALIDATION_FAILED", "排序可以写 sort=字段 或 sort=字段:asc|desc，字段只能是：" + "、".join(SORTABLE), 400
        )
    statuses = [part.strip() for part in status.split(",")] if status else []
    if any(item not in INVOICE_STATUSES for item in statuses):
        raise AppError("VALIDATION_FAILED", "状态取值不对，只能是：" + "、".join(INVOICE_STATUSES), 400)

    # 文件和报销人都用单独的查询加载（selectinload）。用 joinedload 的话一张票有几个文件就占几行，分页会算错
    stmt = (
        select(Invoice)
        .options(selectinload(Invoice.files), selectinload(Invoice.user))
        .where(*visible_to(user, user_id))
    )
    if q:
        like = "%" + escape_like(q.strip()) + "%"
        conditions = [
            Invoice.seller_name.ilike(like, escape="\\"),
            Invoice.invoice_number.ilike(like, escape="\\"),
            Invoice.buyer_name.ilike(like, escape="\\"),
            exists().where(InvoiceItem.invoice_id == Invoice.id, InvoiceItem.name.ilike(like, escape="\\")),
        ]
        if is_finance(user):
            # 财务看的是全公司的票，要能按报销人姓名找；员工只看自己的票，用不着
            conditions.append(exists().where(User.id == Invoice.user_id, User.name.ilike(like, escape="\\")))
        stmt = stmt.where(or_(*conditions))
    if statuses:
        stmt = stmt.where(Invoice.status.in_(statuses))
    if category:
        stmt = stmt.where(Invoice.category == category)
    if buyer_kind:
        stmt = stmt.where(Invoice.buyer_kind == buyer_kind)
    if date_from is not None:
        stmt = stmt.where(Invoice.issue_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(Invoice.issue_date <= date_to)

    column = getattr(Invoice, key)
    order = column.desc().nulls_last() if descending else column.asc().nulls_last()
    found = paginate(db, stmt.order_by(order, Invoice.id), page, page_size)
    return PageResult[InvoiceSummary](items=to_summaries(db, found["items"]), total=found["total"])


@router.get("/summary")  # 要排在 /{invoice_id} 前面，不然会被当成一个票号
def invoice_summary(db: DB, user: CurrentUser, user_id: int | None = None) -> InvoiceStatusCounts:
    """各种状态各有多少张，页面顶部的数字用。"""
    rows = db.execute(select(Invoice.status, func.count()).where(*visible_to(user, user_id)).group_by(Invoice.status))
    counts = dict(rows.all())
    return InvoiceStatusCounts(**{name: counts.get(name, 0) for name in INVOICE_STATUSES})


@router.get("/{invoice_id}")
def get_invoice(invoice_id: int, db: DB, user: CurrentUser) -> InvoiceDetail:
    return to_detail(db, load_invoice(db, user, invoice_id))


@router.get("/{invoice_id}/file")
def get_invoice_file(invoice_id: int, db: DB, user: CurrentUser, storage: Storage, kind: str = "pdf") -> FileResponse:
    """取原件。存储目录不对外暴露，只能经过这里、过了权限检查才能读。"""
    invoice = load_invoice(db, user, invoice_id)
    file_row = next((f for f in invoice.files if f.kind == kind), None)
    if file_row is None:
        raise not_found(f"{kind} 文件")
    path = storage.resolve(file_row.file_path)
    if not path.is_file():
        raise AppError("FILE_MISSING", "发票文件在服务器上找不到了，请联系管理员", 410)
    media_type, extension = MEDIA_TYPES[kind], kind
    if kind == "image":  # 图片落盘时扩展名是统一的，下载时按文件头认出真实类型，浏览器才能直接显示
        with path.open("rb") as handle:
            detected = image_type(handle.read(16))
        media_type, extension = detected or (MEDIA_TYPES[kind], "bin")
    filename = quote(f"{invoice.invoice_number or invoice.id}.{extension}")
    disposition = f"inline; filename*=UTF-8''{filename}"
    return FileResponse(path, media_type=media_type, headers={"Content-Disposition": disposition})


@router.get("/{invoice_id}/similar")
def similar_invoices(invoice_id: int, db: DB, user: CurrentUser) -> PageResult[InvoiceSummary]:
    """第三层软预警用来看：销方、金额、日期相近的已报销发票。

    QA-D2：普通员工只看得到自己名下的相似票，不暴露其他员工的姓名/票号/备注；
    财务和管理员保留全公司结果，便于核对跨人重复报销。"""
    invoice = load_invoice(db, user, invoice_id)
    found = service.similar_reimbursed(
        db,
        seller_tax_no=invoice.seller_tax_no,
        total_cents=invoice.total_cents,
        issue_date=invoice.issue_date,
        exclude_id=invoice.id,
        only_user_id=None if is_finance(user) else user.id,
    )
    return PageResult[InvoiceSummary](items=to_summaries(db, found), total=len(found))


@router.patch("/{invoice_id}")
def update_invoice(invoice_id: int, body: InvoiceUpdate, request: Request, db: DB, user: CurrentUser) -> InvoiceDetail:
    invoice = load_invoice(db, user, invoice_id)
    changes = body.model_dump(exclude_unset=True)
    if "buyer_kind" in changes and not is_finance(user):
        raise forbidden("只有财务能改抬头类型、放行抬头异常的票")
    return to_detail(db, service.update_fields(db, invoice, user, changes, client_ip(request)))


@router.post("/{invoice_id}/review")
def review_invoice(invoice_id: int, body: ReviewRequest, request: Request, db: DB, user: CurrentUser) -> InvoiceDetail:
    invoice = load_invoice(db, user, invoice_id)
    if invoice.status != "pending_review":
        raise AppError("STATE_CONFLICT", "只有待复核的发票需要复核", 409)
    return to_detail(db, service.review(db, invoice, user, body, client_ip(request)))


@router.delete("/{invoice_id}", status_code=204)
def delete_invoice(invoice_id: int, request: Request, db: DB, user: CurrentUser, storage: Storage) -> None:
    service.remove(db, load_invoice(db, user, invoice_id), user, storage, client_ip(request))


def to_summaries(db, invoices: list[Invoice]) -> list[InvoiceSummary]:
    """列表行，顺带填所属批次号：被锁定的票要显示占着它的批次。"""
    batch_ids = {invoice.locked_by_batch_id for invoice in invoices if invoice.locked_by_batch_id}
    batch_nos = (
        dict(db.execute(select(Batch.id, Batch.batch_no).where(Batch.id.in_(batch_ids))).all()) if batch_ids else {}
    )
    summaries = []
    for invoice in invoices:
        summary = InvoiceSummary.model_validate(invoice)
        summary.locked_batch_no = batch_nos.get(invoice.locked_by_batch_id)
        summaries.append(summary)
    return summaries


def to_detail(db, invoice: Invoice) -> InvoiceDetail:
    detail = InvoiceDetail.model_validate(invoice)  # 报销人、复核人的姓名由模型上的属性给出
    if invoice.locked_by_batch_id:
        detail.locked_batch_no = db.scalar(select(Batch.batch_no).where(Batch.id == invoice.locked_by_batch_id))
    return detail
