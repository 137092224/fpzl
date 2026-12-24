"""启动 worker 进程：uv run python -m app.worker

生产环境单独跑一个（和后端进程分开）；开发时可以把配置 WORKER_EMBEDDED 设为 true，让后端进程顺带启动。
"""

import logging
import signal
import threading

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db.session import SessionLocal
from app.storage.deps import get_storage
from app.worker.loop import run_forever

log = logging.getLogger(__name__)


def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level)
    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    log.info("worker 启动，每 %.1f 秒检查一次排队任务", settings.worker_poll_seconds)
    with SessionLocal() as db:
        run_forever(db, get_storage(), stop, settings.worker_poll_seconds)
    log.info("worker 已停止")


if __name__ == "__main__":
    main()
