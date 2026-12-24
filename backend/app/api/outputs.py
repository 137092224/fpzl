"""三件套输出接口：合并发票 PDF、报销明细表 xlsx、套打单据 PDF、生成历史、套打校准。
本人或财务、任意批次状态都能生成；生成的文件存 storage 的 outputs/ 下，不计配额。"""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import DB, CurrentUser
from app.audit import audit, client_ip
from app.core.errors import AppError
from app.models import Batch, BatchOutput, Invoice, PrintOffset, User
from app.outputs import detail as detail_output
from app.outputs import merged as merged_output
from app.outputs import voucher as voucher_output
from app.schemas.batch import (
    BatchOutputOut,
    DetailXlsxIn,
    MergedPdfIn,
    PrintOffsetIn,
    PrintOffsetOut,
    PrintOffsetsResult,
    VoucherIn,
)
from app.schemas.common import PageResult
from app.services import batches as service
from app.storage.deps import get_storage
from app.storage.local import LocalStorage

router = APIRouter(tags=["输出"])
Storage = Annotated[LocalStorage, Depends(get_storage)]

ALLOWANCE_LABELS = {"travel": "差旅补贴", "meal": "餐补", "lodging_saving": "住宿节约补贴"}
CATEGORY_FIELDS = {
    "餐饮": "meal_cents",
    "住宿": "lodging_cents",
    "加油": "fuel_cents",
    "交通": "transport_cents",
    "其他": "other_cents",
}


@router.post("/batches/{batch_id}/outputs/merged-pdf")
def merged_pdf(
    batch_id: int, request: Request, db: DB, user: CurrentUser, storage: Storage, body: MergedPdfIn | None = None
) -> Response:
    batch = service.load_visible(db, user, batch_id)
    body = body or MergedPdfIn()
    entries = _merged_entries(db, batch, storage)
    if not entries:
        raise AppError("VALIDATION_FAILED", "批次里没有发票，不能生成合并 PDF", 400)
    data = merged_output.build_merged_pdf(entries, layout=body.layout, tags=body.tags)
    params = {"layout": body.layout, "tags": body.tags}
    _save_output(db, batch, user, storage, "merged_pdf", "pdf", data, params, client_ip(request))
    return _file_response(data, "application/pdf", f"{batch.batch_no}-merged.pdf")


@router.post("/batches/{batch_id}/outputs/detail-xlsx")
def detail_xlsx(
    batch_id: int,
    request: Request,
    db: DB,
    user: CurrentUser,
    storage: Storage,
    body: DetailXlsxIn | None = None,
) -> Response:
    batch = service.load_visible(db, user, batch_id)
    owner = db.get(User, batch.user_id)
    data = detail_output.build_detail_xlsx(
        {
            "batch_no": batch.batch_no,
            "title": batch.title,
            "user_name": owner.name if owner else "",
            "generated_date": date.today(),
            "rows": _detail_rows(db, batch),
        }
    )
    _save_output(db, batch, user, storage, "detail_xlsx", "xlsx", data, {}, client_ip(request))
    return _file_response(
        data,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        f"{batch.batch_no}-detail.xlsx",
    )


@router.post("/batches/{batch_id}/outputs/voucher")
def voucher(
    batch_id: int, request: Request, db: DB, user: CurrentUser, storage: Storage, body: VoucherIn | None = None
) -> Response:
    batch = service.load_visible(db, user, batch_id)
    body = body or VoucherIn()
    voucher_type = body.voucher_type or batch.voucher_type
    data = voucher_output.build_voucher_pdf(
        _voucher_data(db, batch, voucher_type),
        voucher_type,
        mode=body.mode,
        offset_x_mm=body.offset_x_mm,
        offset_y_mm=body.offset_y_mm,
    )
    params = {
        "voucher_type": voucher_type,
        "mode": body.mode,
        "offset_x_mm": body.offset_x_mm,
        "offset_y_mm": body.offset_y_mm,
        "printer_name": body.printer_name,
    }
    _save_output(db, batch, user, storage, "voucher_pdf", "pdf", data, params, client_ip(request))
    return _file_response(data, "application/pdf", f"{batch.batch_no}-voucher-{voucher_type}.pdf")


@router.get("/batches/{batch_id}/outputs")
def list_outputs(batch_id: int, db: DB, user: CurrentUser) -> PageResult[BatchOutputOut]:
    batch = service.load_visible(db, user, batch_id)
    outputs = list(
        db.scalars(
            select(BatchOutput)
            .where(BatchOutput.batch_id == batch.id)
            .order_by(BatchOutput.generated_at.desc(), BatchOutput.id.desc())
        )
    )
    return PageResult[BatchOutputOut](
        items=[BatchOutputOut.model_validate(item) for item in outputs], total=len(outputs)
    )


@router.get("/print-offsets")
def list_print_offsets(db: DB, user: CurrentUser, voucher_type: str | None = None) -> PrintOffsetsResult:
    if voucher_type is not None and voucher_type not in ("simaa", "kingdee"):
        raise AppError("VALIDATION_FAILED", "单据类型只能是 simaa（西玛）或 kingdee（金蝶）", 400)
    stmt = select(PrintOffset).where(PrintOffset.user_id == user.id)
    if voucher_type:
        stmt = stmt.where(PrintOffset.voucher_type == voucher_type)
    rows = list(db.scalars(stmt.order_by(PrintOffset.voucher_type, PrintOffset.printer_name)))
    return PrintOffsetsResult(items=[_offset_out(row) for row in rows], total=len(rows))


@router.put("/print-offsets")
def save_print_offset(body: PrintOffsetIn, request: Request, db: DB, user: CurrentUser) -> PrintOffsetOut:
    row = db.scalar(
        select(PrintOffset).where(
            PrintOffset.user_id == user.id,
            PrintOffset.voucher_type == body.voucher_type,
            PrintOffset.printer_name == body.printer_name,
        )
    )
    if row is None:
        row = PrintOffset(user_id=user.id, voucher_type=body.voucher_type, printer_name=body.printer_name)
        db.add(row)
    row.offset_x_mm = Decimal(str(round(body.offset_x_mm, 1)))
    row.offset_y_mm = Decimal(str(round(body.offset_y_mm, 1)))
    row.updated_at = datetime.now(UTC)
    db.flush()
    audit(
        db,
        user.id,
        "batch.print_offset_update",
        "print_offset",
        row.id,
        {
            "voucher_type": body.voucher_type,
            "printer_name": body.printer_name,
            "offset_x_mm": body.offset_x_mm,
            "offset_y_mm": body.offset_y_mm,
        },
        client_ip(request),
    )
    db.commit()
    db.refresh(row)
    return _offset_out(row)


def _offset_out(row: PrintOffset) -> PrintOffsetOut:
    return PrintOffsetOut(
        id=row.id,
        voucher_type=row.voucher_type,
        printer_name=row.printer_name,
        offset_x_mm=float(row.offset_x_mm),
        offset_y_mm=float(row.offset_y_mm),
        updated_at=row.updated_at,
    )


def _file_response(data: bytes, media_type: str, filename: str) -> Response:
    disposition = f"attachment; filename*=UTF-8''{quote(filename)}"
    return Response(content=data, media_type=media_type, headers={"Content-Disposition": disposition})


def _save_output(db, batch, user, storage, kind, extension, data, params, ip) -> BatchOutput:
    relative, sha256 = storage.save_output(batch.id, extension, data)
    output = BatchOutput(
        batch_id=batch.id, kind=kind, file_path=relative, file_sha256=sha256, params=params, generated_by=user.id
    )
    db.add(output)
    db.flush()
    detail = {"kind": kind, "output_id": output.id, "params": params}
    audit(db, user.id, "batch.output_generate", "batch", batch.id, detail, ip)
    try:
        db.commit()
    except Exception:
        storage.delete_output(relative)  # 记录没存上，文件也别留
        raise
    return output


def _bound_invoices(db, batch: Batch) -> dict[int, Invoice]:
    mappings = service.active_mappings(db, batch.id)
    if not mappings:
        return {}
    return {
        invoice.id: invoice
        for invoice in db.scalars(
            select(Invoice)
            .options(selectinload(Invoice.files), selectinload(Invoice.items), selectinload(Invoice.user))
            .where(Invoice.id.in_([item.invoice_id for item in mappings]))
        )
    }


def _merged_entries(db, batch: Batch, storage: LocalStorage) -> list[dict]:
    """批次里绑定的发票（去重），每张挑打印用的文件：优先 PDF，其次图片，都没有就占位。"""
    entries = []
    for invoice in _bound_invoices(db, batch).values():
        file_row = next((item for item in invoice.files if item.kind == "pdf"), None) or next(
            (item for item in invoice.files if item.kind == "image"), None
        )
        file_path = None
        if file_row is not None:
            file_path = storage.resolve(file_row.file_path)
            if not file_path.is_file():
                raise AppError("FILE_MISSING", "发票文件在服务器上找不到了，请联系管理员", 410)
        entries.append(
            {
                "invoice_id": invoice.id,
                "file_kind": file_row.kind if file_row else None,
                "file_path": file_path,
                "invoice_number": invoice.invoice_number,
                "seller_name": invoice.seller_name,
                "category": invoice.category,
                "total_cents": invoice.total_cents,
                "issue_date": invoice.issue_date,
            }
        )
    return entries


def _detail_rows(db, batch: Batch) -> list[dict]:
    if batch.source_mode == "B2":
        return [
            {
                "expense_date": row.expense_date,
                "project": row.project,
                "meal_cents": row.meal_cents,
                "lodging_cents": row.lodging_cents,
                "fuel_cents": row.fuel_cents,
                "transport_cents": row.transport_cents,
                "other_cents": row.other_cents,
                "note": row.note,
            }
            for row in service.batch_rows(db, batch.id)
        ]
    # A 模式：发票按开票日期成行（项目写销方，金额进对应分类列），补贴行按开始日期穿插
    invoices = _bound_invoices(db, batch)
    rows: list[tuple[date, int, dict]] = []
    for mapping in service.active_mappings(db, batch.id):
        invoice = invoices.get(mapping.invoice_id)
        if invoice is None:
            continue
        row = {
            "expense_date": invoice.issue_date,
            "project": invoice.seller_name or invoice.invoice_number or "发票",
            "meal_cents": 0,
            "lodging_cents": 0,
            "fuel_cents": 0,
            "transport_cents": 0,
            "other_cents": 0,
            "note": invoice.invoice_number,
        }
        row[CATEGORY_FIELDS.get(invoice.category or "其他", "other_cents")] = mapping.allocated_cents
        rows.append((invoice.issue_date or date.max, 0, row))
    for allowance in service.batch_allowances(db, batch.id):
        label = ALLOWANCE_LABELS[allowance.kind]
        row = {
            "expense_date": allowance.start_date,
            "project": f"{label}（{allowance.place}）" if allowance.place else label,
            "meal_cents": 0,
            "lodging_cents": 0,
            "fuel_cents": 0,
            "transport_cents": 0,
            "other_cents": 0,
            "note": (
                f"{allowance.start_date.isoformat()} 至 {allowance.end_date.isoformat()}，"
                f"{allowance.days} 天 × ¥{allowance.rate_cents / 100:.2f}"
            ),
        }
        row[CATEGORY_FIELDS[service.ALLOWANCE_CATEGORY[allowance.kind]]] = allowance.amount_cents
        rows.append((allowance.start_date, 1, row))
    rows.sort(key=lambda item: (item[0], item[1]))
    return [row for _when, _kind, row in rows]


def _voucher_data(db, batch: Batch, voucher_type: str) -> dict:
    owner = db.get(User, batch.user_id)
    totals = service.category_totals(db, batch)
    if voucher_type == "kingdee":
        long_distance, city = _transport_split(db, batch, totals.get("交通", 0))
        rows = voucher_output.kingdee_rows(
            totals,
            long_distance_cents=long_distance,
            city_cents=city,
            meal_allowance_cents=_meal_allowance(db, batch),
            grand_total_cents=batch.grand_total_cents,
        )
    else:
        rows = voucher_output.simaa_rows(totals)
    counts, _missing = service._batch_aggregates(db, [batch.id])
    return {
        "user_name": owner.name if owner else "",
        "department": owner.department if owner else "",
        "job_title": owner.job_title if owner else "",
        "date_str": date.today().isoformat(),
        "trip_route": batch.trip_route or "",
        "trip_purpose": batch.trip_purpose or "",
        "trip_period": _trip_period(batch),
        "rows": rows,
        "grand_total_cents": batch.grand_total_cents,
        "loan_cents": batch.loan_cents,
        # 报销 - 借款：正数公司应补员工、负数员工应退公司、零不退不补（口径 C1）
        "refund_cents": batch.grand_total_cents - batch.loan_cents,
        "invoice_count": counts.get(batch.id, 0),
    }


def _trip_period(batch: Batch) -> str:
    if batch.trip_start_date and batch.trip_end_date:
        # 单据上这一格不宽，结束日期只写月日：2026-09-14~09-15 2天
        period = f"{batch.trip_start_date.isoformat()}~{batch.trip_end_date:%m-%d}"
        return f"{period} {batch.trip_days}天" if batch.trip_days else period
    if batch.trip_start_date:
        return batch.trip_start_date.isoformat()
    return ""


def _meal_allowance(db, batch: Batch) -> int:
    """伙食补助金额：A 模式的 meal 补贴行 + B2 餐饮格子的 allowance。"""
    if batch.source_mode == "B2":
        return sum(cell.allowance_cents for cell, _row in service.batch_cells(db, batch.id) if cell.category == "餐饮")
    return sum(item.amount_cents for item in service.batch_allowances(db, batch.id) if item.kind == "meal")


def _transport_split(db, batch: Batch, transport_total: int) -> tuple[int, int]:
    """交通类拆车船费和市内交通费，按每张票的票种和明细关键词判，不按比例拆。
    没有发票对应的部分（无票支出）默认归车船费，见 voucher.classify_transport。"""
    invoices = _bound_invoices(db, batch)
    long_distance = city = classified = 0
    for mapping in service.active_mappings(db, batch.id):
        invoice = invoices.get(mapping.invoice_id)
        if invoice is None or invoice.category != "交通":
            continue
        texts = [invoice.invoice_type, invoice.seller_name] + [item.name for item in invoice.items]
        if voucher_output.classify_transport(texts) == "市内交通费":
            city += mapping.allocated_cents
        else:
            long_distance += mapping.allocated_cents
        classified += mapping.allocated_cents
    long_distance += transport_total - classified
    return long_distance, city
