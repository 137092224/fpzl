"""后台补充接口：AI 通道、AI 用量、审计日志、统计、历史导入。

权限：AI 通道/用量/审计/历史导入仅管理员；统计财务和管理员可看。
整个路由的请求体上限放宽到历史导入的 20 MB（其余接口都是小 JSON，不受影响）；
协调者在 main.py 里 include_router(admin_extra.router, prefix="/api/v1") 即可。
"""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, File, Form, Request, UploadFile, status
from sqlalchemy import case, func, select

from app.ai import client as ai_client
from app.ai.crypto import AiCryptoError
from app.api.deps import DB, Page, PageSize, paginate, require_roles
from app.audit import client_ip
from app.core.config import get_settings
from app.core.errors import AppError
from app.models import AiModelConfig, AiUsageLog, AuditLog, Batch, Invoice, User
from app.models.invoice import INVOICE_STATUSES
from app.schemas.admin_extra import (
    AdminStats,
    AiModelCreate,
    AiModelPublic,
    AiModelTestResult,
    AiModelUpdate,
    AiUsageItem,
    AiUsagePage,
    AiUsageSummary,
    AuditLogItem,
    HistoryImportResult,
    MonthlyImport,
    UserOption,
)
from app.schemas.common import PageResult
from app.services import ai_models, maintenance

router = APIRouter(prefix="/admin", tags=["后台·AI与统计"], max_body_size=get_settings().history_import_max_bytes)
Admin = Annotated[User, require_roles("admin")]
Finance = Annotated[User, require_roles("finance")]

# 业务时间统一按 Asia/Shanghai（UTC+8）切分：月度统计和日期筛选都以北京时间的月份/零点为准
SHANGHAI = ZoneInfo("Asia/Shanghai")


# ---------------------------------------------------------------- AI 通道


@router.get("/ai-models")
def list_ai_models(db: DB, _: Admin) -> PageResult[AiModelPublic]:
    items = [ai_models.to_public(config) for config in ai_models.list_models(db)]
    return PageResult[AiModelPublic](items=items, total=len(items))


@router.post("/ai-models", status_code=status.HTTP_201_CREATED)
def create_ai_model(body: AiModelCreate, request: Request, db: DB, admin: Admin) -> AiModelPublic:
    return ai_models.to_public(ai_models.create_model(db, body, admin.id, client_ip(request)))


@router.patch("/ai-models/{model_id}")
def update_ai_model(model_id: int, body: AiModelUpdate, request: Request, db: DB, admin: Admin) -> AiModelPublic:
    return ai_models.to_public(ai_models.update_model(db, model_id, body, admin.id, client_ip(request)))


@router.delete("/ai-models/{model_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_ai_model(model_id: int, request: Request, db: DB, admin: Admin) -> None:
    ai_models.delete_model(db, model_id, admin.id, client_ip(request))


@router.post("/ai-models/{model_id}/test")
def test_ai_model(model_id: int, db: DB, _: Admin) -> AiModelTestResult:
    """连通性测试。不记用量、不记审计；密钥解不开时 ok=false 并说明原因。"""
    config = ai_models.get_model(db, model_id)
    try:
        api_key = ai_models.decrypt_key(config)
    except AiCryptoError as exc:
        return AiModelTestResult(ok=False, latency_ms=0, error=str(exc), model=config.model)
    result = ai_client.test_connection(base_url=config.base_url, api_key=api_key, model=config.model)
    return AiModelTestResult(**result)


# ---------------------------------------------------------------- AI 用量


@router.get("/ai-usage")
def list_ai_usage(
    db: DB,
    _: Admin,
    date_from: str | None = None,
    date_to: str | None = None,
    user_id: int | None = None,
    model_config_id: int | None = None,
    ok: bool | None = None,
    page: Page = 1,
    page_size: PageSize = 50,
) -> AiUsagePage:
    stmt = select(AiUsageLog).order_by(AiUsageLog.created_at.desc(), AiUsageLog.id.desc())
    stmt = _usage_filters(stmt, date_from, date_to, user_id, model_config_id, ok)
    found = paginate(db, stmt, page, page_size)
    logs = found["items"]
    names = _names(db, User, [log.user_id for log in logs])
    model_names = _names(db, AiModelConfig, [log.model_config_id for log in logs])
    items = [
        AiUsageItem(
            id=log.id,
            user_id=log.user_id,
            user_name=names.get(log.user_id),
            model_config_id=log.model_config_id,
            model_name=model_names.get(log.model_config_id),
            invoice_id=log.invoice_id,
            purpose=log.purpose,
            input_tokens=log.input_tokens,
            output_tokens=log.output_tokens,
            latency_ms=log.latency_ms,
            ok=log.ok,
            error=log.error,
            created_at=log.created_at,
        )
        for log in logs
    ]
    return AiUsagePage(items=items, total=found["total"], summary=_usage_summary(db, stmt))


def _usage_filters(stmt, date_from, date_to, user_id, model_config_id, ok):
    if bound := _date_bound(date_from, end=False):
        stmt = stmt.where(AiUsageLog.created_at >= bound)
    if bound := _date_bound(date_to, end=True):
        stmt = stmt.where(AiUsageLog.created_at < bound)
    if user_id is not None:
        stmt = stmt.where(AiUsageLog.user_id == user_id)
    if model_config_id is not None:
        stmt = stmt.where(AiUsageLog.model_config_id == model_config_id)
    if ok is not None:
        stmt = stmt.where(AiUsageLog.ok.is_(ok))
    return stmt


def _usage_summary(db, filtered_stmt) -> AiUsageSummary:
    """summary 按筛选条件算全部，不分页。"""
    subquery = filtered_stmt.order_by(None).subquery()
    total, input_tokens, output_tokens, avg_latency, failed = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(subquery.c.input_tokens), 0),
            func.coalesce(func.sum(subquery.c.output_tokens), 0),
            func.avg(subquery.c.latency_ms),
            func.coalesce(func.sum(case((subquery.c.ok.is_(False), 1), else_=0)), 0),
        ).select_from(subquery)
    ).one()
    return AiUsageSummary(
        total_calls=total or 0,
        total_input_tokens=int(input_tokens or 0),
        total_output_tokens=int(output_tokens or 0),
        avg_latency_ms=round(float(avg_latency), 2) if avg_latency is not None else 0.0,
        failed_calls=int(failed or 0),
    )


# ---------------------------------------------------------------- 审计日志


@router.get("/audit-logs")
def list_audit_logs(
    db: DB,
    _: Admin,
    actor_id: int | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    entity_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: Page = 1,
    page_size: PageSize = 50,
) -> PageResult[AuditLogItem]:
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
    if actor_id is not None:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id is not None:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    if bound := _date_bound(date_from, end=False):
        stmt = stmt.where(AuditLog.created_at >= bound)
    if bound := _date_bound(date_to, end=True):
        stmt = stmt.where(AuditLog.created_at < bound)
    found = paginate(db, stmt, page, page_size)
    names = _names(db, User, [row.actor_id for row in found["items"]])
    items = [
        AuditLogItem(
            id=row.id,
            actor_id=row.actor_id,
            actor_name=names.get(row.actor_id),
            action=row.action,
            entity_type=row.entity_type,
            entity_id=row.entity_id,
            detail=row.detail or {},
            ip=str(row.ip) if row.ip else None,
            created_at=row.created_at,
        )
        for row in found["items"]
    ]
    return PageResult[AuditLogItem](items=items, total=found["total"])


# ---------------------------------------------------------------- 统计


@router.get("/stats")
def admin_stats(db: DB, _: Finance) -> AdminStats:
    invoice_counts = dict(db.execute(select(Invoice.status, func.count()).group_by(Invoice.status)).all())
    batch_counts = dict(
        db.execute(select(Batch.status, func.count()).where(Batch.deleted_at.is_(None)).group_by(Batch.status)).all()
    )
    total_users, storage_used, storage_quota = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(User.storage_used_bytes), 0),
            func.coalesce(func.sum(User.storage_quota_bytes), 0),
        )
    ).one()
    since_30d = datetime.now(UTC) - timedelta(days=30)
    ai_calls, ai_failed = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(case((AiUsageLog.ok.is_(False), 1), else_=0)), 0),
        ).where(AiUsageLog.created_at >= since_30d)
    ).one()
    return AdminStats(
        invoice_status_counts={name: invoice_counts.get(name, 0) for name in INVOICE_STATUSES},
        pending_review=invoice_counts.get("pending_review", 0),
        held=invoice_counts.get("held", 0),
        total_users=total_users or 0,
        storage_used_bytes=int(storage_used or 0),
        storage_quota_bytes=int(storage_quota or 0),
        batch_status_counts={name: batch_counts.get(name, 0) for name in ("draft", "submitted", "archived")},
        monthly_imports=_monthly_imports(db),
        ai_calls_30d=ai_calls or 0,
        ai_failed_30d=int(ai_failed or 0),
    )


def _monthly_imports(db) -> list[MonthlyImport]:
    """最近 12 个月每月导入的发票数（按入库时间），没数据的月份补 0，旧的在前。

    月份按 Asia/Shanghai 切分，在数据库里用 date_trunc + GROUP BY 聚合，
    不把全表时间拉回 Python 循环里数。
    """
    today = datetime.now(SHANGHAI).date()
    months = []
    year, month = today.year, today.month
    for _ in range(12):
        months.append((year, month))
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    months.reverse()
    start = datetime(months[0][0], months[0][1], 1, tzinfo=SHANGHAI).astimezone(UTC)
    month_expr = func.date_trunc("month", Invoice.created_at.op("AT TIME ZONE")("Asia/Shanghai"))
    rows = db.execute(select(month_expr, func.count()).where(Invoice.created_at >= start).group_by(month_expr)).all()
    counts = {(year, month): 0 for year, month in months}
    for month_start, count in rows:
        key = (month_start.year, month_start.month)
        if key in counts:
            counts[key] = int(count)
    return [MonthlyImport(month=f"{year:04d}-{month:02d}", count=counts[(year, month)]) for year, month in months]


# ---------------------------------------------------------------- 用户简表（按人筛选）


@router.get("/user-options")
def list_user_options(db: DB, _: Finance) -> PageResult[UserOption]:
    """供财务和管理员按姓名筛选批次/审计/AI 用量使用（QA-E3），只返回最小非敏感字段。"""
    users = db.scalars(select(User).order_by(User.id)).all()
    items = [UserOption.model_validate(user) for user in users]
    return PageResult[UserOption](items=items, total=len(items))


# ---------------------------------------------------------------- 历史导入


@router.post("/history-import")
async def history_import(
    request: Request,
    db: DB,
    admin: Admin,
    file: Annotated[UploadFile, File()],
    preview: Annotated[bool, Form()] = False,
    user_id: Annotated[int | None, Form()] = None,
) -> HistoryImportResult:
    """上传历史已报销发票清单（xlsx）。preview=true 只解析校验不入库。"""
    data = await file.read()
    if len(data) > get_settings().history_import_max_bytes:
        raise AppError("PAYLOAD_TOO_LARGE", "文件超过 20 MB 上限", 413)
    result = maintenance.import_history(
        db, data, preview=preview, user_id=user_id, actor_id=admin.id, ip=client_ip(request)
    )
    return HistoryImportResult(**result)


# ---------------------------------------------------------------- 工具


def _names(db, model, ids: list[int]) -> dict[int, str]:
    wanted = sorted(set(ids))
    if not wanted:
        return {}
    return dict(db.execute(select(model.id, model.name).where(model.id.in_(wanted))).all())


def _date_bound(value: str | None, *, end: bool) -> datetime | None:
    """筛选的日期界。给纯日期（2026-12-24）时按 Asia/Shanghai 零点切分：
    date_from 取当天北京时间零点、date_to 取次日北京时间零点（不含），
    这样选“到 24 号”能把 24 号全天都算进来；给完整时间则按时间本身。"""
    if not value:
        return None
    text = value.strip()
    try:
        if len(text) == 10:
            parsed = date.fromisoformat(text)
            bound = datetime(parsed.year, parsed.month, parsed.day, tzinfo=SHANGHAI)
            if end:
                bound += timedelta(days=1)
            return bound.astimezone(UTC)
        parsed_dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise AppError("VALIDATION_FAILED", f"日期格式不对：{value}", 400) from exc
    if parsed_dt.tzinfo is None:
        parsed_dt = parsed_dt.replace(tzinfo=UTC)
    return parsed_dt + timedelta(microseconds=1) if end else parsed_dt
