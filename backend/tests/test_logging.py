"""请求编号：同一个请求的访问日志、报错日志和响应头里是同一个编号。"""

import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.errors import register_handlers
from app.core.logging import RequestIdFilter, RequestLogMiddleware, access_log


def _collect_request_ids():
    """给访问日志临时挂一个处理器，在写出日志的那一刻读出请求编号。"""
    seen = []

    class Grab(logging.Handler):
        def emit(self, record):
            RequestIdFilter().filter(record)
            seen.append(record.request_id)

    return Grab(level=logging.INFO), seen


def test_access_log_line_carries_the_request_id(client):
    grab, seen = _collect_request_ids()
    access_log.addHandler(grab)
    previous_level = access_log.level
    access_log.setLevel(logging.INFO)
    try:
        first = client.get("/api/v1/health")
        second = client.get("/api/v1/health")
    finally:
        access_log.removeHandler(grab)
        access_log.setLevel(previous_level)

    ids = [first.headers["x-request-id"], second.headers["x-request-id"]]
    assert len(set(ids)) == 2 and all(len(rid) == 12 for rid in ids)  # 每个请求一个新编号
    assert seen == ids  # 访问日志那一行的编号和响应头里的一致


def test_error_inside_a_request_is_logged_with_its_request_id(caplog):
    """接口里出了没预料到的错：响应头给用户一个编号，拿这个编号能在日志里找到那一段报错。"""
    app = FastAPI()
    app.add_middleware(RequestLogMiddleware)
    register_handlers(app)

    @app.get("/boom")
    def boom():
        raise RuntimeError("测试用的异常")

    caplog.handler.addFilter(RequestIdFilter())  # 和正式日志一样，在写日志的那一刻取编号
    client = TestClient(app, raise_server_exceptions=False)
    with caplog.at_level(logging.ERROR):
        response = client.get("/boom")

    assert response.status_code == 500
    assert response.json() == {"code": "INTERNAL", "message": "服务器内部错误", "detail": {}}
    rid = response.headers["x-request-id"]
    error = next(r for r in caplog.records if r.getMessage() == "未处理的异常")
    assert error.request_id == rid
