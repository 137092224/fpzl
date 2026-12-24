"""统一错误：业务代码抛 AppError，这里统一成 {code, message, detail} 的响应。"""

import logging
from http import HTTPStatus

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger(__name__)

HTTP_MESSAGES = {
    404: ("NOT_FOUND", "接口不存在"),
    405: ("METHOD_NOT_ALLOWED", "请求方法不允许"),
    413: ("PAYLOAD_TOO_LARGE", "请求内容超过大小上限"),
}


def envelope(code: str, message: str, detail: dict | None = None) -> dict:
    return {"code": code, "message": message, "detail": detail or {}}


class AppError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, detail: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.detail = detail or {}


def not_found(what: str = "对象") -> AppError:
    return AppError("NOT_FOUND", f"{what}不存在", 404)


def forbidden(message: str = "没有权限") -> AppError:
    return AppError("FORBIDDEN", message, 403)


def register_handlers(app) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content=envelope(exc.code, exc.message, exc.detail))

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        # 路由不存在、方法不对这些由框架抛出的错误，也走统一格式。请求体超过上限的 413 不经过这里，是纯文本
        if exc.status_code in HTTP_MESSAGES:
            code, message = HTTP_MESSAGES[exc.status_code]
        else:
            code, message = f"HTTP_{exc.status_code}", HTTPStatus(exc.status_code).phrase
        return JSONResponse(status_code=exc.status_code, content=envelope(code, message), headers=exc.headers)

    # 没预料到的异常（500）不在这里处理：Exception 的处理器由框架放在最外层执行，那时请求编号已经清掉了。
    # 它在 app/core/logging.py 的请求编号中间件里兜底，报错日志、访问日志、响应头里的编号才是同一个

    @app.exception_handler(RequestValidationError)
    async def handle_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {
                "loc": [str(p) for p in e["loc"]],
                "msg": e["msg"],
                "type": e["type"],
            }
            for e in exc.errors()
        ]
        return JSONResponse(status_code=400, content=envelope("VALIDATION_FAILED", "参数不合法", {"errors": errors}))

    @app.exception_handler(IntegrityError)
    async def handle_integrity(_: Request, exc: IntegrityError) -> JSONResponse:
        log.warning("数据约束冲突: %s", str(exc.orig).splitlines()[0])
        return JSONResponse(status_code=409, content=envelope("STATE_CONFLICT", "数据冲突，请刷新后重试"))

    @app.exception_handler(SQLAlchemyError)
    async def handle_db(_: Request, exc: SQLAlchemyError) -> JSONResponse:
        log.exception("数据库错误")
        return JSONResponse(status_code=500, content=envelope("INTERNAL", "服务器内部错误"))
