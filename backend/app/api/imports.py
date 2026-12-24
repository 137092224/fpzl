"""导入：上传文件建任务、看任务状态和每个文件的结果、进度推送。

进度是服务器推送事件（text/event-stream）。浏览器的 EventSource 不能带 Authorization 请求头，
前端用 fetch 读流即可。事件三种：progress（进度变化）、item（一个文件有了结果）、done（任务结束）。
"""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import DB, CurrentUser, Page, PageSize, SessionFactory, StreamUser, is_finance, paginate
from app.audit import client_ip
from app.core.config import get_settings
from app.core.errors import forbidden, not_found
from app.models import ImportItem, ImportTask, User
from app.schemas.common import PageResult
from app.schemas.imports import ImportItemPublic, ImportTaskPublic
from app.services.uploads import ingest
from app.storage.deps import get_storage
from app.storage.local import LocalStorage

# 这个路由下的请求体上限比全站默认值大：一次上传的所有文件加起来不超过 import_max_total_bytes。
# 用的是框架自带的 max_body_size，超出时直接回 413
router = APIRouter(prefix="/imports", tags=["导入"], max_body_size=get_settings().import_max_total_bytes)
Storage = Annotated[LocalStorage, Depends(get_storage)]
TERMINAL = ("done", "failed", "cancelled")
EVENT_INTERVAL = 0.5  # 秒。每次轮询数据库一次，有变化才推
PING_AFTER = 15.0  # 秒。这么久没有任何事件就发一行注释，免得代理把连接当成空闲断掉
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


@router.post("", status_code=202)
def create_import(
    request: Request, db: DB, user: CurrentUser, storage: Storage, files: Annotated[list[UploadFile], File()]
) -> ImportTaskPublic:
    task = ingest(db, user, storage, files, client_ip(request))
    return task_public(db, task)


@router.get("/{task_id}")
def get_import(task_id: int, db: DB, user: CurrentUser) -> ImportTaskPublic:
    return task_public(db, _load_task(db, task_id, user))


@router.get("/{task_id}/items")
def list_import_items(
    task_id: int,
    db: DB,
    user: CurrentUser,
    result: str | None = None,
    page: Page = 1,
    page_size: PageSize = 50,
) -> PageResult[ImportItemPublic]:
    _load_task(db, task_id, user)
    stmt = select(ImportItem).where(ImportItem.task_id == task_id).order_by(ImportItem.id)
    if result:
        stmt = stmt.where(ImportItem.result == result)
    found = paginate(db, stmt, page, page_size)
    return PageResult[ImportItemPublic](
        items=[ImportItemPublic.model_validate(item) for item in found["items"]], total=found["total"]
    )


@router.get("/{task_id}/events")
async def import_events(task_id: int, request: Request, user: StreamUser, sessions: SessionFactory):
    """进度推送。这里不能用跟着请求走的数据库会话：响应要发很久，会话开着就等于一直占着连接池。"""
    with sessions() as db:
        _load_task(db, task_id, user)
    stream = event_stream(task_id, sessions, request.is_disconnected)
    return StreamingResponse(stream, media_type="text/event-stream", headers=SSE_HEADERS)


def _load_task(db: Session, task_id: int, user: User) -> ImportTask:
    task = db.get(ImportTask, task_id)
    if task is None:
        raise not_found("导入任务")
    if task.user_id != user.id and not is_finance(user):
        raise forbidden("只能查看自己的导入任务")
    return task


def task_public(db: Session, task: ImportTask) -> ImportTaskPublic:
    counts = dict(
        db.execute(
            select(ImportItem.result, func.count()).where(ImportItem.task_id == task.id).group_by(ImportItem.result)
        ).all()
    )
    return ImportTaskPublic.model_validate(task).model_copy(update={"counts": counts})


def poll(session_factory: Callable[[], Session], task_id: int, after_item_id: int) -> dict:
    """读一次任务的当前状态和新出的结果。每次用一个新的短会话，保证读到的是已提交的最新数据。"""
    with session_factory() as db:
        task = db.get(ImportTask, task_id)
        if task is None:
            return {"status": "cancelled", "total_count": 0, "done_count": 0, "error": "任务不存在", "items": []}
        items = db.scalars(
            select(ImportItem)
            .where(ImportItem.task_id == task_id, ImportItem.id > after_item_id)
            .order_by(ImportItem.id)
        ).all()
        return {
            "status": task.status,
            "total_count": task.total_count,
            "done_count": task.done_count,
            "error": task.error,
            "items": [ImportItemPublic.model_validate(item).model_dump(mode="json") for item in items],
        }


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def event_stream(
    task_id: int, sessions: Callable[[], Session], disconnected, interval: float = EVENT_INTERVAL
) -> AsyncIterator[str]:
    """先推一次当前进度，之后每 interval 秒看一次：有新结果推 item，进度变了推 progress，任务结束推 done 并关流。"""
    last_item_id, last_done, last_status, idle = 0, None, None, 0.0
    while True:
        snapshot = await run_in_threadpool(poll, sessions, task_id, last_item_id)
        for item in snapshot["items"]:
            last_item_id = item["id"]
            yield _sse("item", item)
        progress = {
            "status": snapshot["status"],
            "total_count": snapshot["total_count"],
            "done_count": snapshot["done_count"],
        }
        if (progress["done_count"], progress["status"]) != (last_done, last_status):
            yield _sse("progress", progress)
        if snapshot["status"] in TERMINAL:
            yield _sse("done", {**progress, "error": snapshot["error"]})
            return
        last_done, last_status = progress["done_count"], progress["status"]
        if await disconnected():
            return
        if snapshot["items"]:
            idle = 0.0
        else:
            idle += interval
            if idle >= PING_AFTER:
                yield ": ping\n\n"
                idle = 0.0
        await asyncio.sleep(interval)
