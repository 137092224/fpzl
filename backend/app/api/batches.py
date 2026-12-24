"""报销批次接口：创建、列表、详情、草稿修改、格子操作、状态流转。
业务规则在 services/batches.py，这里只做参数校验和权限判断。"""

from datetime import date

from fastapi import APIRouter, Request

from app.api.deps import DB, CurrentUser, Page, PageSize, is_finance
from app.audit import client_ip
from app.core.errors import forbidden
from app.schemas.batch import (
    AllowancesIn,
    BatchCreate,
    BatchDetail,
    BatchSummary,
    BatchUpdate,
    CandidateInvoice,
    CandidatesResult,
    InvoiceIdsIn,
    ReasonIn,
    RowsIn,
    SwapIn,
    UnvoucheredIn,
)
from app.schemas.common import PageResult
from app.services import batches as service

router = APIRouter(prefix="/batches", tags=["批次"])


@router.post("", status_code=201)
def create_batch(body: BatchCreate, request: Request, db: DB, user: CurrentUser) -> BatchDetail:
    """A 模式勾选发票加补贴；B2 模式交明细行，服务端自动配票。锁不上的票在 failed_invoice_ids 里。"""
    batch, failed = service.create_batch(db, user, body, client_ip(request))
    return service.detail(db, batch, failed)


@router.get("")
def list_batches(
    db: DB,
    user: CurrentUser,
    status: str | None = None,
    voucher_type: str | None = None,
    source_mode: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    user_id: int | None = None,
    page: Page = 1,
    page_size: PageSize = 50,
) -> PageResult[BatchSummary]:
    found = service.list_batches(
        db,
        user,
        status=status,
        voucher_type=voucher_type,
        source_mode=source_mode,
        date_from=date_from,
        date_to=date_to,
        user_id=user_id,
        page=page,
        page_size=page_size,
    )
    return PageResult[BatchSummary](items=found["items"], total=found["total"])


@router.get("/{batch_id}")
def get_batch(batch_id: int, db: DB, user: CurrentUser) -> BatchDetail:
    return service.detail(db, service.load_visible(db, user, batch_id))


@router.patch("/{batch_id}")
def update_batch(batch_id: int, body: BatchUpdate, request: Request, db: DB, user: CurrentUser) -> BatchDetail:
    batch = service.update_batch(db, service.load_own(db, user, batch_id), user, body, client_ip(request))
    return service.detail(db, batch)


@router.delete("/{batch_id}", status_code=204)
def delete_batch(batch_id: int, request: Request, db: DB, user: CurrentUser) -> None:
    service.delete_batch(db, service.load_own(db, user, batch_id), user, client_ip(request))


@router.post("/{batch_id}/invoices")
def add_invoices(batch_id: int, body: InvoiceIdsIn, request: Request, db: DB, user: CurrentUser) -> BatchDetail:
    batch = service.load_own(db, user, batch_id)
    failed = service.add_invoices(db, batch, user, body.invoice_ids, client_ip(request))
    return service.detail(db, batch, failed)


@router.delete("/{batch_id}/invoices/{invoice_id}")
def remove_invoice(batch_id: int, invoice_id: int, request: Request, db: DB, user: CurrentUser) -> BatchDetail:
    batch = service.remove_invoice(db, service.load_own(db, user, batch_id), user, invoice_id, client_ip(request))
    return service.detail(db, batch)


@router.put("/{batch_id}/allowances")
def replace_allowances(batch_id: int, body: AllowancesIn, request: Request, db: DB, user: CurrentUser) -> BatchDetail:
    batch = service.replace_allowances(
        db, service.load_own(db, user, batch_id), user, body.allowances, client_ip(request)
    )
    return service.detail(db, batch)


@router.put("/{batch_id}/rows")
def replace_rows(batch_id: int, body: RowsIn, request: Request, db: DB, user: CurrentUser) -> BatchDetail:
    batch = service.replace_rows(db, service.load_own(db, user, batch_id), user, body, client_ip(request))
    return service.detail(db, batch)


@router.post("/{batch_id}/match")
def rematch(batch_id: int, request: Request, db: DB, user: CurrentUser) -> BatchDetail:
    batch = service.rematch(db, service.load_own(db, user, batch_id), user, client_ip(request))
    return service.detail(db, batch)


@router.get("/{batch_id}/cells/{cell_id}/candidates")
def candidates(batch_id: int, cell_id: int, db: DB, user: CurrentUser) -> CandidatesResult:
    batch = service.load_own(db, user, batch_id)
    items = []
    for invoice, bound, allocated in service.candidates(db, batch, cell_id):
        item = CandidateInvoice.model_validate(invoice)
        item.locked_batch_no = batch.batch_no if invoice.locked_by_batch_id == batch.id else None
        item.bound = bound
        item.allocated_cents = allocated
        items.append(item)
    return CandidatesResult(items=items, total=len(items))


@router.post("/{batch_id}/cells/{cell_id}/swap")
def swap(batch_id: int, cell_id: int, body: SwapIn, request: Request, db: DB, user: CurrentUser) -> BatchDetail:
    batch = service.swap(db, service.load_own(db, user, batch_id), user, cell_id, body.invoice_ids, client_ip(request))
    return service.detail(db, batch)


@router.post("/{batch_id}/cells/{cell_id}/unvouchered")
def unvouchered(
    batch_id: int, cell_id: int, body: UnvoucheredIn, request: Request, db: DB, user: CurrentUser
) -> BatchDetail:
    batch = service.set_unvouchered(
        db, service.load_own(db, user, batch_id), user, cell_id, body.unvouchered, client_ip(request)
    )
    return service.detail(db, batch)


@router.post("/{batch_id}/submit")
def submit(batch_id: int, request: Request, db: DB, user: CurrentUser) -> BatchDetail:
    batch = service.submit(db, service.load_own(db, user, batch_id), user, client_ip(request))
    return service.detail(db, batch)


@router.post("/{batch_id}/withdraw")
def withdraw(batch_id: int, request: Request, db: DB, user: CurrentUser) -> BatchDetail:
    batch = service.withdraw(db, service.load_own(db, user, batch_id), user, client_ip(request))
    return service.detail(db, batch)


@router.post("/{batch_id}/return")
def return_batch(batch_id: int, body: ReasonIn, request: Request, db: DB, user: CurrentUser) -> BatchDetail:
    _require_finance(user)
    batch = service.return_batch(db, service.load_batch(db, batch_id), user, body.reason, client_ip(request))
    return service.detail(db, batch)


@router.post("/{batch_id}/archive")
def archive(batch_id: int, request: Request, db: DB, user: CurrentUser) -> BatchDetail:
    _require_finance(user)
    batch = service.archive(db, service.load_batch(db, batch_id), user, client_ip(request))
    return service.detail(db, batch)


@router.post("/{batch_id}/unarchive")
def unarchive(batch_id: int, body: ReasonIn, request: Request, db: DB, user: CurrentUser) -> BatchDetail:
    _require_finance(user)
    batch = service.unarchive(db, service.load_batch(db, batch_id), user, body.reason, client_ip(request))
    return service.detail(db, batch)


def _require_finance(user) -> None:
    if not is_finance(user):
        raise forbidden("只有财务和管理员能做这个操作")
