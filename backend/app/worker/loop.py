"""后台任务：认领导入任务并处理，顺带跑维护任务（草稿过期、临时输出清理、一致性检查）。

认领用一条带 FOR UPDATE SKIP LOCKED 的更新语句，多个 worker 同时认领也不会拿到同一个任务。
认领时写一次心跳，之后每处理完一个文件更新一次；太久没有心跳的任务才算卡住，才放回队列。
所以同时跑多个 worker 是安全的（内嵌模式 + 独立进程一起开也不会互相抢任务）。

一个任务被认领后，worker 却异常退出（比如某个坏文件让解析库崩溃），任务会停在 running：
心跳超时后放回队列重试。为了不让这种任务把 worker 拖进反复崩溃，每个任务最多认领 MAX_ATTEMPTS 次。
"""

import logging
import threading
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import ImportTask
from app.services import maintenance
from app.services.importer import process_task
from app.storage.deps import get_storage
from app.storage.local import LocalStorage

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
RECOVER_INTERVAL = 60.0  # 秒。跑着的时候每隔这么久检查一次有没有卡住的任务
# 维护任务的间隔（秒）：草稿锁过期每分钟、临时输出清理每小时、一致性检查每天
MAINTENANCE_INTERVALS = {"expire_drafts": 60.0, "cleanup_outputs": 3600.0, "consistency": 86400.0}
GIVE_UP = "多次处理都没有完成，已停止重试。请重新上传；如果还是失败，请联系管理员"


def claim_next(db: Session) -> tuple[int, int] | None:
    """认领最早的一个排队任务，返回（任务号, 这是第几次认领）；没有就返回 None。"""
    row = db.execute(
        update(ImportTask)
        .where(
            ImportTask.id
            == select(ImportTask.id)
            .where(ImportTask.status == "queued")
            .order_by(ImportTask.id)
            .limit(1)
            .with_for_update(skip_locked=True)
            .scalar_subquery()
        )
        .values(status="running", attempts=ImportTask.attempts + 1, heartbeat_at=datetime.now(UTC))
        .returning(ImportTask.id, ImportTask.attempts)
    ).first()
    db.commit()
    return (row.id, row.attempts) if row else None


def recover_stuck(db: Session, stale_seconds: float | None = None) -> int:
    """把卡在 running、并且太久没有心跳的任务放回队列，没做完的文件会接着处理。

    只看心跳，不看 worker 是谁：正在处理的任务心跳是新的，不会被别的 worker 抢走。
    心跳为空的任务（认领它的进程没来得及写）按卡住处理。
    """
    seconds = get_settings().worker_stale_seconds if stale_seconds is None else stale_seconds
    cutoff = datetime.now(UTC) - timedelta(seconds=seconds)
    count = db.execute(
        update(ImportTask)
        .where(
            ImportTask.status == "running",
            or_(ImportTask.heartbeat_at.is_(None), ImportTask.heartbeat_at < cutoff),
        )
        .values(status="queued")
    ).rowcount
    db.commit()
    return count


def run_once(db: Session, storage: LocalStorage | None = None) -> int | None:
    """认领并处理一个任务。返回处理的任务号；没有可处理的任务返回 None。"""
    if storage is None:
        storage = get_storage()
    for _ in range(50):  # 放弃重试的任务不算“处理”，跳过它继续认领下一个
        claimed = claim_next(db)
        if claimed is None:
            return None
        task_id, attempts = claimed
        if attempts <= MAX_ATTEMPTS:
            process_task(db, task_id, storage)
            return task_id
        log.error("导入任务 %s 已认领 %d 次都没有完成，不再重试", task_id, attempts)
        db.execute(update(ImportTask).where(ImportTask.id == task_id).values(status="failed", error=GIVE_UP))
        db.commit()
        storage.remove_staging(task_id)
    return None


def run_forever(db: Session, storage: LocalStorage, stop: threading.Event, poll_seconds: float) -> None:
    """循环处理，直到 stop 被设置。单个任务的故障不会让循环停下。

    维护任务（草稿过期每分钟、输出清理每小时、一致性检查每天）启动时先各跑一次，
    之后按间隔跑；维护出错只记日志，不影响导入任务。run_once 的行为不变。
    """
    _recover(db)
    last_check = time.monotonic()
    last_maintenance: dict[str, float] = {}
    _run_due_maintenance(db, storage, last_maintenance)
    while not stop.is_set():
        try:
            if run_once(db, storage) is None:
                stop.wait(poll_seconds)
        except Exception:
            db.rollback()
            log.exception("worker 处理任务出错，稍后重试")
            stop.wait(poll_seconds)
        if time.monotonic() - last_check >= RECOVER_INTERVAL:
            last_check = time.monotonic()
            _recover(db)
        _run_due_maintenance(db, storage, last_maintenance)


def due_maintenance(last_run: dict[str, float], now: float) -> list[str]:
    """哪些维护任务到期了。没跑过的算到期（启动时先跑一次）。"""
    return [
        name
        for name, interval in MAINTENANCE_INTERVALS.items()
        if name not in last_run or now - last_run[name] >= interval
    ]


def _run_due_maintenance(db: Session, storage: LocalStorage, last_run: dict[str, float]) -> None:
    now = time.monotonic()
    for name in due_maintenance(last_run, now):
        last_run[name] = now  # 先记时间：这次失败了也等下一个间隔再试，不每轮都撞
        try:
            if name == "expire_drafts":
                maintenance.expire_draft_locks(db)
            elif name == "cleanup_outputs":
                maintenance.cleanup_outputs(db, storage)
            else:
                maintenance.consistency_check(db)
        except Exception:
            db.rollback()
            log.exception("维护任务 %s 出错，稍后再试", name)


def _recover(db: Session) -> None:
    """回收卡住的任务。回收本身出错（比如数据库不通）不能把循环带崩。"""
    try:
        recovered = recover_stuck(db)
    except Exception:
        db.rollback()
        log.exception("回收卡住的导入任务时出错，稍后再试")
        return
    if recovered:
        log.info("把 %d 个卡住的导入任务放回队列", recovered)
