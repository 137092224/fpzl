"""日志：每个请求一个编号，写进该请求的全部日志和响应头。"""

import contextvars
import logging
import sys
import time
import uuid

from fastapi.responses import JSONResponse

from app.core.errors import envelope

request_id_var = contextvars.ContextVar("request_id", default="-")
access_log = logging.getLogger("zpt.access")
log = logging.getLogger(__name__)

RESPONSE_HEADER = "x-request-id"


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


def setup_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s"))
    handler.addFilter(RequestIdFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())


def new_request_id() -> str:
    return uuid.uuid4().hex[:12]


class RequestLogMiddleware:
    """纯 ASGI 中间件：请求编号在同一任务里设置，后续的同步接口和日志都能取到。

    没预料到的异常也在这里兜底。框架自己的兜底在最外层，执行到那里时本中间件已经退出、编号已经清掉，
    500 的响应头和报错日志里就都没有编号了；在这里处理，报错日志、访问日志、响应头里的编号才是同一个。
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        rid = new_request_id()
        token = request_id_var.set(rid)
        start = time.perf_counter()
        status, started = 0, False

        async def send_wrapper(message) -> None:
            nonlocal status, started
            if message["type"] == "http.response.start":
                status, started = message["status"], True
                headers = list(message.get("headers", []))
                headers.append((RESPONSE_HEADER.encode(), rid.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            log.exception("未处理的异常")
            status = 500
            if not started:  # 响应已经开始发（比如传文件传到一半）就没法再改成 500 了
                response = JSONResponse(status_code=500, content=envelope("INTERNAL", "服务器内部错误"))
                await response(scope, receive, send_wrapper)
        finally:
            elapsed_ms = (time.perf_counter() - start) * 1000
            # 先写日志再清编号：反过来的话这一行的编号永远是空的
            access_log.info("%s %s %s %.0fms", scope["method"], scope["path"], status, elapsed_ms)
            request_id_var.reset(token)
