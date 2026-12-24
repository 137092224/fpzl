"""导入流水线（docs/04 第 5.1 节）。worker 对任务里的每个文件依次执行下面几步，
任何一步失败都记下原因、继续下一个文件：

    文件查重（R2）→ 解析 → 红字判定（R15）→ 字段校验（R3）→ 票号查重与合并（R1、R19）
    → 分类（R16）→ 抬头判定（R11）→ 落库并扣配额 → 写结果

几个要点：

  - 防重靠唯一约束兜底（invoices.fingerprint、invoice_files.file_sha256）。先查一次只是为了给出清楚的原因，
    真正的并发安全靠约束；撞车时这个文件按“重复”记，任务里的其他文件不受影响。
  - 每个文件处理完就提交一次，进度随时看得到；任务中途断掉，重启后接着处理没做完的文件。
  - 读不出票面的文件（扫描件、照片、OFD、不认识的版式）也建一条“待复核”的记录，票面字段为空，
    等人工填写（R17：不猜字段）。照片和无文字层的 PDF 例外：配了启用的 vision 通道时先走 AI
    识别（第 4 片），识别结果过与直读相同的校验、置信度够高才可用，否则同样进待复核；
    通道调用失败时该文件记 parse_failed 并说明原因，任务不崩溃。
  - 同一个任务里票号相同的文件合并成一条记录；XML 排在前面处理，票面字段取自结构化的 XML（R19）。
"""

import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple

import pymupdf
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai import extract as ai_extract
from app.ai.client import AiCallError
from app.ai.crypto import AiCryptoError
from app.ai.extract import AiExtractError
from app.audit import audit
from app.models import AiUsageLog, ImportItem, ImportTask, Invoice, InvoiceFile, InvoiceItem, User
from app.models.invoice import CATEGORIES
from app.parsing import NotAnInvoice, ParsedInvoice, UnreadableInvoice, parse_invoice
from app.parsing.pdf_text import MM
from app.schemas.invoice import InvoiceFields, InvoiceItemFields
from app.services import ai_models, rules
from app.services.invoice_checks import (
    OTHER_CATEGORY,
    CheckResult,
    categorize,
    check_invoice,
    judge_buyer,
    make_fingerprint,
)
from app.services.invoices import similar_reimbursed
from app.storage.local import LocalStorage, StorageError, human_size

log = logging.getLogger(__name__)

HOLDABLE = ("available", "pending_review")  # 被红冲时，这些状态的票转“暂停使用”
STATUS_LABELS = {
    "pending_review": "待复核",
    "available": "可用",
    "draft_locked": "已被报销单占用",
    "submitted_locked": "已提交",
    "reimbursed": "已报销",
    "held": "暂停使用",
}


class QuotaExceeded(Exception):
    """存储空间不够。shortfall 是还差多少字节。"""

    def __init__(self, shortfall: int) -> None:
        super().__init__(f"存储空间还差 {shortfall} 字节")
        self.shortfall = shortfall


@dataclass
class FileOutcome:
    result: str  # import_items.result 的取值
    message: str
    invoice_id: int | None = None


@dataclass
class TaskContext:
    """一个任务里各步共用的东西。"""

    task: ImportTask
    storage: LocalStorage
    user_name: str | None
    category_rules: dict
    company: dict
    hold_other_titles: bool
    ai_confidence_threshold: int = 90  # 规则 ai.confidence_threshold，低于它 AI 结果进待复核
    created: dict[str, int] = field(default_factory=dict)  # 本任务里已入池的发票：指纹 → 发票号
    placed: list[str] = field(default_factory=list)  # 正在处理的文件里，已经复制到正式目录的路径


def process_task(db: Session, task_id: int, storage: LocalStorage) -> None:
    """处理一个已认领（status = running）的任务。

    每个文件处理完就提交一次。单个文件的意外错误只算这个文件失败，不影响其他文件；
    任务级的故障（比如数据库断了）把任务放回队列等下次重试，暂存文件保留，重试时接着处理没做完的文件。

    文件的复制和暂存文件的删除都放在提交之后：数据库提交成功，复制到正式目录的文件才算数、暂存文件才删；
    提交没成功，复制出来的文件删掉、暂存文件留着，重试时还能从头再读一遍。
    """
    task = db.get(ImportTask, task_id)
    if task is None or task.status != "running":
        return
    try:
        entries = storage.read_manifest(task_id)
        entries.sort(key=lambda entry: entry["kind"] != "xml")  # XML 先处理，票面字段取自它（R19）
        done = Counter(item.file_sha256 for item in db.scalars(select(ImportItem).where(ImportItem.task_id == task_id)))
        context = _context(db, task, storage)
        for entry in entries:
            if done[entry["sha256"]]:
                done[entry["sha256"]] -= 1  # 上次中断前已经处理过这个文件
                continue
            context.placed.clear()
            try:
                outcome = _process_entry(db, context, entry)
            except Exception:  # 程序处理这个文件时出了错：记下这一个，继续下一个
                db.rollback()
                _undo_placed(storage, context)
                log.exception("处理文件 %s（任务 %s）时出错", entry["name"], task_id)
                outcome = FileOutcome("parse_failed", "处理这个文件时程序出错，已记录日志；请联系管理员")
            db.add(
                ImportItem(
                    task_id=task_id,
                    file_name=entry["name"],
                    file_sha256=entry["sha256"],
                    result=outcome.result,
                    invoice_id=outcome.invoice_id,
                    message=outcome.message,
                )
            )
            task.done_count += 1
            task.heartbeat_at = datetime.now(UTC)  # 让别的 worker 知道这个任务还在处理
            try:
                db.commit()
            except Exception:
                db.rollback()
                _undo_placed(storage, context)  # 暂存文件留着，放回队列后重试
                raise
            context.placed.clear()
            _discard_staged(storage, task_id, entry)
        task.status = "done"
        task.finished_at = datetime.now(UTC)
        db.commit()
        storage.remove_staging(task_id)
    except Exception as exc:  # 任务级的故障
        log.exception("导入任务 %s 处理中断，放回队列", task_id)
        _requeue(db, task_id, exc)


def _undo_placed(storage: LocalStorage, context: TaskContext) -> None:
    """把这次处理中复制到正式目录、但数据库没有提交的文件删掉，免得留下没人引用的孤儿。"""
    for relative in context.placed:
        try:
            storage.delete(relative)
        except StorageError:
            log.exception("回滚时没能删掉文件 %s，需要人工清理", relative)
    context.placed.clear()


def _discard_staged(storage: LocalStorage, task_id: int, entry: dict) -> None:
    """提交成功之后删掉这个文件的暂存副本。删不掉也不影响结果：任务结束时整个暂存目录都会清。"""
    try:
        storage.discard(storage.staged_path(task_id, entry["stored"]))
    except StorageError:
        log.exception("暂存文件 %s（任务 %s）没删掉，任务结束时会一并清理", entry["stored"], task_id)


def _requeue(db: Session, task_id: int, exc: Exception) -> None:
    try:
        db.rollback()
        task = db.get(ImportTask, task_id)
        task.status, task.error = "queued", f"处理中断，等待重试：{exc}"[:512]
        db.commit()
    except Exception:  # 数据库本身不通：任务停在 running，worker 重启时会回收
        db.rollback()
        log.exception("导入任务 %s 放回队列失败，worker 重启后会自动回收", task_id)


def _context(db: Session, task: ImportTask, storage: LocalStorage) -> TaskContext:
    user = db.get(User, task.user_id)
    return TaskContext(
        task=task,
        storage=storage,
        user_name=user.name if user else None,
        category_rules=rules.get_rule(db, "category.map"),
        company=rules.get_rule(db, "company.info"),
        hold_other_titles=rules.get_rule(db, "buyer.other_policy").get("action", "hold") == "hold",
        ai_confidence_threshold=rules.get_rule(db, "ai.confidence_threshold").get("percent", 90),
    )


def _process_entry(db: Session, context: TaskContext, entry: dict) -> FileOutcome:
    """处理一个文件。这个函数里不删暂存文件：提交成功之后由 process_task 统一删。"""
    task, storage = context.task, context.storage
    staged = storage.staged_path(task.id, entry["stored"])
    sha = entry["sha256"]

    if db.scalar(select(InvoiceFile.id).where(InvoiceFile.file_sha256 == sha)):  # 1. 文件查重（R2）
        return FileOutcome("duplicate_file", "这个文件之前已经上传过")

    try:  # 2. 解析（按路径读，不把整个文件读进内存）
        parsed = parse_invoice(staged)
    except NotAnInvoice:
        return FileOutcome("parse_failed", "不是能识别的发票文件，请上传 PDF、XML、OFD 或照片")
    except UnreadableInvoice as unreadable:
        try:
            outcome = _try_ai_extract(db, context, entry, unreadable)  # 配了视觉通道时先 AI 识别
            return outcome if outcome is not None else _create_for_manual_entry(db, context, entry, unreadable)
        except QuotaExceeded as exc:
            return _quota_outcome(exc.shortfall)

    if parsed.is_red:  # 3. 红字发票（R15）
        return FileOutcome("red_invoice", _hold_flushed_invoice(db, context, parsed))

    fields, checks = _fields_of(parsed)  # 4. 字段校验（R3）
    try:
        return _store_fields(db, context, entry, parsed, fields, checks)
    except QuotaExceeded as exc:
        return _quota_outcome(exc.shortfall)


def _store_fields(
    db: Session,
    context: TaskContext,
    entry: dict,
    parsed: ParsedInvoice,
    fields: InvoiceFields,
    checks: CheckResult,
    *,
    parse_method: str = "direct",
    ai_confidence: int | None = None,
    ai_category: str | None = None,
    extra_problems: tuple[str, ...] = (),
) -> FileOutcome:
    """票号查重与合并（R1、R19）→ 落库。直读和 AI 识别共用这一段，配额、文件落盘都在里面。"""
    fingerprint = (
        make_fingerprint(fields.invoice_number, fields.invoice_code, fields.invoice_type) or f"IMG:{entry['sha256']}"
    )
    if fingerprint in context.created:
        return _merge_file(db, context, entry, db.get(Invoice, context.created[fingerprint]))
    existing_id = db.scalar(select(Invoice.id).where(Invoice.fingerprint == fingerprint))
    if existing_id is not None:
        existing = db.get(Invoice, existing_id)
        if existing.user_id == context.task.user_id:
            label = STATUS_LABELS[existing.status]
            return FileOutcome("duplicate_invoice", f"这张发票你已经导入过（当前状态：{label}）")
        return FileOutcome("duplicate_invoice", "这张发票已经被人导入，不能重复报销；有疑问请联系财务")
    return _create_invoice(
        db,
        context,
        entry,
        parsed,
        fields,
        checks,
        fingerprint,
        parse_method=parse_method,
        ai_confidence=ai_confidence,
        ai_category=ai_category,
        extra_problems=extra_problems,
    )


def _try_ai_extract(
    db: Session, context: TaskContext, entry: dict, unreadable: UnreadableInvoice
) -> FileOutcome | None:
    """照片/扫描件走 AI 识别。没配启用的 vision 通道、或文件类型不适合识别时返回 None，
    调用方按老样子建待复核记录等人工填写；通道调用失败返回 parse_failed（任务不崩溃）。

    每次调用都写 ai_usage_logs（成功失败都写）。脱敏见 app/ai/extract.py 的说明：
    提示词要求不输出身份证号等个人信息，落库前再过滤一遍；图片本身仍可能含
    个人信息，发往外部接口前需确认服务商可接收。
    """
    if entry["kind"] not in ("image", "pdf") or unreadable.layout_type != "image":
        return None  # OFD、不认识的版式、损坏的 PDF 不送 AI，人工填写
    channel = ai_models.pick_vision_channel(db)
    if channel is None:
        return None
    staged = context.storage.staged_path(context.task.id, entry["stored"])
    try:
        result = ai_extract.extract_invoice(
            base_url=channel.base_url,
            api_key=ai_models.decrypt_key(channel),
            model=channel.model,
            file_path=staged,
            kind=entry["kind"],
        )
    except (AiCallError, AiExtractError, AiCryptoError) as exc:
        _log_ai_usage(db, context, channel.id, ok=False, error=str(exc), exc=exc)
        return FileOutcome("parse_failed", f"AI识别通道不可用：{exc}"[:512])
    fields = result.fields
    checks = check_invoice(fields)  # 与直读相同的校验（R3）
    is_red = (
        (fields.invoice_type is not None and "红字" in fields.invoice_type)
        or (fields.amount_cents is not None and fields.amount_cents < 0)
        or (fields.total_cents is not None and fields.total_cents < 0)
        or (fields.total_in_words or "").strip().startswith("负")
    )
    if is_red:
        # R15 / QA-D1：AI 识别出的红字发票同样不入池（口径 C6），与直读路径一致；用量照常记。
        # 模型可能按绝对值读数把金额填成正数，所以票种含「红字」、大写以「负」开头也算红字信号
        parsed = ParsedInvoice(layout_type=unreadable.layout_type)
        message = _hold_flushed_invoice(db, context, parsed)
        _log_ai_usage(db, context, channel.id, ok=True, result=result)
        return FileOutcome("red_invoice", message)
    problems = []
    if result.confidence < context.ai_confidence_threshold:
        problems.append(f"AI识别置信度 {result.confidence} 低于阈值 {context.ai_confidence_threshold}，请人工复核")
    geometry = _geometry(staged) if entry["kind"] == "pdf" else None
    parsed = ParsedInvoice(
        layout_type=unreadable.layout_type,
        page_count=geometry.page_count if geometry else None,
        page_width_mm=geometry.page_width_mm if geometry else None,
        page_height_mm=geometry.page_height_mm if geometry else None,
    )
    try:
        outcome = _store_fields(
            db,
            context,
            entry,
            parsed,
            fields,
            checks,
            parse_method="ai",
            ai_confidence=result.confidence,
            ai_category=result.category,
            extra_problems=tuple(problems),
        )
    except QuotaExceeded:
        _log_ai_usage(db, context, channel.id, ok=True, result=result)
        raise
    _log_ai_usage(db, context, channel.id, ok=True, result=result, invoice_id=outcome.invoice_id)
    return outcome


def _log_ai_usage(
    db: Session,
    context: TaskContext,
    model_config_id: int,
    *,
    ok: bool,
    error: str | None = None,
    result=None,
    exc: Exception | None = None,
    invoice_id: int | None = None,
) -> None:
    """记一行用量。随这个文件的导入结果一起提交，成功失败都留痕。"""
    source = result if result is not None else exc
    db.add(
        AiUsageLog(
            user_id=context.task.user_id,
            model_config_id=model_config_id,
            invoice_id=invoice_id,
            purpose="extract",
            input_tokens=getattr(source, "input_tokens", 0) or 0,
            output_tokens=getattr(source, "output_tokens", 0) or 0,
            latency_ms=getattr(source, "latency_ms", 0) or 0,
            ok=ok,
            error=error[:512] if error else None,
        )
    )
    db.flush()


def _quota_outcome(shortfall: int) -> FileOutcome:
    message = f"存储空间不够，还差 {human_size(shortfall)}。删掉不要的发票，或请管理员调大配额后重新上传"
    return FileOutcome("quota_exceeded", message)


def _fields_of(parsed: ParsedInvoice) -> tuple[InvoiceFields, CheckResult]:
    """解析结果转成票面结构。读不完整的明细行不收，并记成一条要复核的原因。"""
    items, problems = [], []
    for line_no, item in enumerate(parsed.items, 1):
        if not item.name.strip() or item.amount_cents is None or item.tax_cents is None:
            problems.append(f"第 {line_no} 行明细读不完整")
            continue
        items.append(
            InvoiceItemFields(
                name=item.name.strip()[:128],
                tax_category=_clip(item.tax_category, 64),
                tax_code=_clip(item.tax_code, 32),
                spec=_clip(item.spec, 64),
                quantity=_numeric(item.quantity, 18, 4),
                unit_price=_numeric(item.unit_price, 18, 6),
                tax_rate=_clip(item.tax_rate, 16),
                amount_cents=item.amount_cents,
                tax_cents=item.tax_cents,
                extra=item.extra,
            )
        )
    fields = InvoiceFields(
        invoice_type=_clip(parsed.invoice_type, 32),
        invoice_number=_clip(parsed.invoice_number, 32),
        invoice_code=_clip(parsed.invoice_code, 12),
        seller_name=_clip(parsed.seller_name, 128),
        seller_tax_no=_clip(parsed.seller_tax_no, 20),
        buyer_name=_clip(parsed.buyer_name, 128),
        buyer_tax_no=_clip(parsed.buyer_tax_no, 20),
        issue_date=parsed.issue_date,
        amount_cents=parsed.amount_cents,
        tax_cents=parsed.tax_cents,
        total_cents=parsed.total_cents,
        total_in_words=_clip(parsed.total_in_words, 64),
        items=items,
        extra=dict(parsed.extra),
    )
    checks = check_invoice(fields)
    checks.problems[:0] = problems
    return fields, checks


def _create_invoice(
    db: Session,
    context: TaskContext,
    entry: dict,
    parsed: ParsedInvoice,
    fields: InvoiceFields,
    checks: CheckResult,
    fingerprint: str,
    *,
    parse_method: str = "direct",
    ai_confidence: int | None = None,
    ai_category: str | None = None,
    extra_problems: tuple[str, ...] = (),
) -> FileOutcome:
    task = context.task
    problems = list(dict.fromkeys([*extra_problems, *checks.problems]))
    extra = dict(fields.extra)
    amount, tax, total = fields.amount_cents, fields.tax_cents, fields.total_cents
    if amount is None or tax is None or amount < 0 or tax < 0:
        amount = tax = total = None  # 库里要求金额非负且“价税合计 = 金额 + 税额”。读不全或为负就记为未知，等人工填
    elif total is not None and total != amount + tax:
        extra["printed_total_cents"] = total  # 票面印的价税合计留在 extra 里，复核时对照
        total = amount + tax
    else:
        total = amount + tax

    category, source = categorize(fields.items, context.category_rules)  # 6. 分类（R16）
    # 口径 C6：规则分类（税收分类简称/关键词）优先于 AI 分类，仅当规则未命中时才用合法的 AI 分类兜底
    if category is None and ai_category in CATEGORIES:
        category, source = ai_category, "ai"
    buyer_kind = judge_buyer(fields, context.user_name, context.company)  # 7. 抬头（R11）
    status, result = "available", "ok"
    if problems:
        status, result = "pending_review", "review"
    elif buyer_kind == "other" and context.hold_other_titles:
        status, result = "held", "held_title"
    extra["review_problems"] = problems
    extra["review_warnings"] = list(checks.warnings)
    if status == "available":
        suspects = _suspects(db, fields)
        if suspects:
            extra["suspect_duplicate"] = suspects

    invoice = Invoice(
        user_id=task.user_id,
        status=status,
        parse_method=parse_method,
        ai_confidence=ai_confidence,
        layout_type=parsed.layout_type,
        invoice_type=fields.invoice_type,
        invoice_number=fields.invoice_number,
        invoice_code=fields.invoice_code,
        fingerprint=fingerprint,
        seller_name=fields.seller_name,
        seller_tax_no=fields.seller_tax_no,
        buyer_name=fields.buyer_name,
        buyer_tax_no=fields.buyer_tax_no,
        buyer_kind=buyer_kind,
        issue_date=fields.issue_date,
        amount_cents=amount,
        tax_cents=tax,
        total_cents=total,
        total_in_words=fields.total_in_words,
        extra=extra,
        category=category or OTHER_CATEGORY,
        category_source=source or "default",
        items=[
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
        ],
    )
    invoice_id = _persist(db, context, entry, invoice, parsed)
    if invoice_id is None:
        return FileOutcome("duplicate_invoice", "这个文件或这张发票刚刚被别人导入了")

    if result == "ok":
        message = f"已入池，分类：{invoice.category}"
        if extra.get("suspect_duplicate"):
            message += "。提示：池里有销方和金额相同、日期相近的已报销发票，请核对是否重复"
        return FileOutcome(result, message, invoice_id)
    if result == "held_title":
        return FileOutcome(result, "购买方既不是公司也不是你本人，已暂停使用，等财务确认", invoice_id)
    return FileOutcome(result, "需要复核：" + "；".join(problems), invoice_id)


def _create_for_manual_entry(
    db: Session, context: TaskContext, entry: dict, unreadable: UnreadableInvoice
) -> FileOutcome:
    """读不出票面的文件：建一条空的待复核记录，把文件存好，等人工填写（R17）。"""
    task = context.task
    invoice = Invoice(
        user_id=task.user_id,
        status="pending_review",
        parse_method="manual",
        layout_type=unreadable.layout_type,
        fingerprint=f"IMG:{entry['sha256']}",  # 复核填上票号后换成按票号算的指纹
        buyer_kind="unknown",
        extra={"needs_manual_entry": True, "review_problems": [unreadable.reason]},
    )
    invoice_id = _persist(db, context, entry, invoice, None)
    if invoice_id is None:
        return FileOutcome("duplicate_invoice", "这个文件刚刚被别人导入了")
    return FileOutcome("review", unreadable.reason, invoice_id)


def _merge_file(db: Session, context: TaskContext, entry: dict, invoice: Invoice) -> FileOutcome:
    """同一次导入里票号相同的文件挂到同一条发票上（R19）。打印用 PDF，所以 PDF 的页面尺寸要记下来。"""
    task, storage = context.task, context.storage
    try:
        with db.begin_nested():
            _claim_quota(db, task.user_id, entry["size"])
            placed = storage.place(task.id, entry["stored"], task.user_id, entry["kind"])
            context.placed.append(placed)  # 记下来：后面任何一步出错，process_task 都要把它删掉
            geometry = _geometry(storage.resolve(placed)) if entry["kind"] == "pdf" else None
            db.add(
                InvoiceFile(
                    invoice_id=invoice.id,
                    user_id=task.user_id,
                    kind=entry["kind"],
                    file_path=placed,
                    file_size_bytes=entry["size"],
                    file_sha256=entry["sha256"],
                    page_count=geometry.page_count if geometry else None,
                    page_width_mm=geometry.page_width_mm if geometry else None,
                    page_height_mm=geometry.page_height_mm if geometry else None,
                )
            )
            db.flush()
    except IntegrityError:
        _undo_placed(storage, context)
        return FileOutcome("duplicate_file", "这个文件刚刚被别人导入了")
    result = {"available": "ok", "held": "held_title"}.get(invoice.status, "review")
    return FileOutcome(result, "票号相同，已合并到同一张发票", invoice.id)


def _persist(
    db: Session, context: TaskContext, entry: dict, invoice: Invoice, parsed: ParsedInvoice | None
) -> int | None:
    """写发票和文件。成功返回发票号；配额不够抛 QuotaExceeded；和别的任务撞车（唯一约束）返回 None。"""
    task, storage = context.task, context.storage
    try:
        with db.begin_nested():  # 出错只回滚这一个文件
            _claim_quota(db, task.user_id, entry["size"])
            db.add(invoice)
            db.flush()
            placed = storage.place(task.id, entry["stored"], task.user_id, entry["kind"])
            context.placed.append(placed)  # 记下来：后面任何一步出错，process_task 都要把它删掉
            db.add(
                InvoiceFile(
                    invoice_id=invoice.id,
                    user_id=task.user_id,
                    kind=entry["kind"],
                    file_path=placed,
                    file_size_bytes=entry["size"],
                    file_sha256=entry["sha256"],
                    page_count=parsed.page_count if parsed else None,
                    page_width_mm=parsed.page_width_mm if parsed else None,
                    page_height_mm=parsed.page_height_mm if parsed else None,
                )
            )
            audit(
                db,
                task.user_id,
                "invoice.import",
                "invoice",
                invoice.id,
                {"task_id": task.id, "layout": invoice.layout_type},
            )
            db.flush()
    except IntegrityError:
        _undo_placed(storage, context)
        return None
    context.created[invoice.fingerprint] = invoice.id
    return invoice.id


def _claim_quota(db: Session, user_id: int, size: int) -> None:
    """预检和扣减在同一条语句里完成，并发上传也不会超额。"""
    claimed = db.execute(
        update(User)
        .where(User.id == user_id, User.storage_used_bytes + size <= User.storage_quota_bytes)
        .values(storage_used_bytes=User.storage_used_bytes + size, updated_at=func.now())
    ).rowcount
    if not claimed:
        user = db.get(User, user_id)
        free = user.storage_quota_bytes - user.storage_used_bytes if user else 0
        raise QuotaExceeded(max(size - free, 1))


def _suspects(db: Session, fields: InvoiceFields) -> list[dict]:
    """第三层软预警：不拦截，只在发票上打标记。"""
    rows = similar_reimbursed(
        db, seller_tax_no=fields.seller_tax_no, total_cents=fields.total_cents, issue_date=fields.issue_date
    )
    return [{"invoice_id": row.id, "issue_date": row.issue_date.isoformat()} for row in rows]


def _hold_flushed_invoice(db: Session, context: TaskContext, parsed: ParsedInvoice) -> str:
    """红字发票不入池。它对应的那张蓝字发票如果已经在池里，记下被红冲的时间并暂停使用。"""
    message = "红字发票不入池"
    reference = parsed.extra.get("red_reference") or {}
    fingerprint = make_fingerprint(reference.get("number"), reference.get("code"))
    blue = db.scalar(select(Invoice).where(Invoice.fingerprint == fingerprint)) if fingerprint else None
    if blue is None:
        return message + "。如果对应的蓝字发票已经报销，请告知财务处理"
    blue.red_flushed_at = datetime.now(UTC)
    if blue.status in HOLDABLE:
        blue.status = "held"
    audit(
        db,
        context.task.user_id,
        "invoice.red_flushed",
        "invoice",
        blue.id,
        {"red_invoice_number": parsed.invoice_number},
    )
    return message + "；对应的蓝字发票已在池中，已暂停使用，等财务核对"


class _Geometry(NamedTuple):
    page_count: int
    page_width_mm: float
    page_height_mm: float


def _geometry(path: Path) -> _Geometry | None:
    """只要页数和页面尺寸，不读票面文字：合并同票号的 PDF 时用不着再解析一遍。"""
    try:
        with pymupdf.open(filename=str(path), filetype="pdf") as doc:
            if doc.needs_pass:
                doc.authenticate("")  # 有的票设了空密码的使用限制
            if doc.is_encrypted:
                return None
            rect = doc[0].rect
            return _Geometry(doc.page_count, round(rect.width / MM, 1), round(rect.height / MM, 1))
    except Exception:
        return None


def _clip(text: str | None, limit: int) -> str | None:
    return text[:limit] if text else None


def _numeric(value: Decimal | None, precision: int, scale: int) -> Decimal | None:
    """数据库的 NUMERIC(precision, scale) 装不下的数不要。"""
    if value is None or value.is_nan() or value.is_infinite() or abs(value) >= Decimal(10) ** (precision - scale):
        return None
    return value
