"""应用入口。所有接口都在 /api/v1 下。"""

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import admin_extra, admin_rules, admin_users, auth, batches, imports, invoices, outputs, system
from app.core.config import get_settings
from app.core.errors import register_handlers
from app.core.logging import RequestLogMiddleware, setup_logging
from app.db.session import SessionLocal
from app.storage.deps import get_storage
from app.worker.loop import run_forever

log = logging.getLogger(__name__)


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        stop = threading.Event()
        if settings.worker_embedded:
            # 开发或单机部署用：后端进程里顺带跑后台任务。只能起一个后端进程。
            # 生产环境用独立的 worker 进程（uv run python -m app.worker），这项保持 false
            threading.Thread(target=_run_worker, args=(stop,), name="zpt-worker", daemon=True).start()
        yield
        stop.set()

    app = FastAPI(
        title=f"{settings.app_name} API",
        version="0.1.0",
        docs_url="/api/v1/docs",
        redoc_url=None,  # 调试页面只留 /api/v1/docs 一个，不在根路径上再开一个
        swagger_ui_oauth2_redirect_url=None,
        openapi_url="/api/v1/openapi.json",
        lifespan=lifespan,
        # 请求体上限，全站默认值。超了框架直接回 413，不会再往下读。导入接口在自己的路由上放宽
        max_body_size=settings.request_max_bytes,
    )
    app.add_middleware(RequestLogMiddleware)
    register_handlers(app)
    app.include_router(system.router, prefix="/api/v1")
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(admin_users.router, prefix="/api/v1")
    app.include_router(admin_rules.router, prefix="/api/v1")
    app.include_router(imports.router, prefix="/api/v1")
    app.include_router(invoices.router, prefix="/api/v1")
    app.include_router(batches.router, prefix="/api/v1")
    app.include_router(outputs.router, prefix="/api/v1")
    app.include_router(admin_extra.router, prefix="/api/v1")
    return app


def _run_worker(stop: threading.Event) -> None:
    try:
        with SessionLocal() as db:
            run_forever(db, get_storage(), stop, get_settings().worker_poll_seconds)
    except Exception:
        log.exception("内嵌的后台任务线程异常退出")


app = create_app()
