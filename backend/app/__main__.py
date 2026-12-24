"""启动接口服务。

    uv run python -m app                      监听 127.0.0.1:8800
    uv run python -m app --host 0.0.0.0       让内网其他机器直接访问（不经反向代理时用）
    uv run python -m app --reload             开发时改了代码自动重启

默认端口是 8800：8000 和 8443 被 C-Lodop 打印控件占用，不能用。
"""

import argparse

import uvicorn

from app.core.config import get_settings
from app.core.logging import setup_logging

DEFAULT_PORT = 8800

# uvicorn 自己的日志改为交给根记录器输出，格式和请求编号才和其他日志一致；访问日志由 RequestLogMiddleware 记
UVICORN_LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "loggers": {
        "uvicorn": {"level": "INFO", "propagate": True},
        "uvicorn.error": {"level": "INFO", "propagate": True},
        "uvicorn.access": {"handlers": [], "level": "CRITICAL", "propagate": False},
    },
}


def main() -> None:
    parser = argparse.ArgumentParser(prog="zpt-server", description="启动智票通后端接口")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认只允许本机访问")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--reload", action="store_true", help="改了代码自动重启，仅开发时用")
    args = parser.parse_args()
    setup_logging(get_settings().log_level)
    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_config=UVICORN_LOGGING,
        access_log=False,
    )


if __name__ == "__main__":
    main()
