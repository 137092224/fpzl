"""运行配置：从环境变量和 backend/.env 读取。"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    # .env 固定按 backend 目录找，不受启动时所在目录影响
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "智票通"
    database_url: str
    secret_key: str
    # 只在执行 init 命令、且 admin 账号还不存在时用一次；没有命令行参数也没有这一项时交互输入
    admin_initial_password: str | None = None
    storage_root: Path = Path("data/storage")
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    refresh_cookie_name: str = "zpt_refresh"
    cookie_secure: bool = True
    worker_embedded: bool = False
    worker_poll_seconds: float = 1.0
    # 认领后的任务多久没有心跳就算卡死，放回队列。设得比单个文件最慢的处理时间长得多
    worker_stale_seconds: int = 300
    draft_lock_days: int = 30
    login_max_failures: int = 5
    # 同一个来源 IP 换着账号试，累计这么多次失败就锁这个来源。设得比单个账号的次数宽，
    # 免得一个办公室里几个人同时输错密码就 everyone 被锁
    login_max_failures_per_ip: int = 20
    login_lock_minutes: int = 5
    # 上传限制。扩展名和文件头都要对得上；单个文件、一次导入的文件数和总大小、ZIP 展开后的大小
    upload_max_bytes: int = 20 * 1024 * 1024
    import_max_files: int = 200
    import_max_total_bytes: int = 100 * 1024 * 1024
    zip_max_uncompressed_bytes: int = 200 * 1024 * 1024
    request_max_bytes: int = 1024 * 1024  # 导入以外的接口，请求体的上限
    log_level: str = "INFO"

    @property
    def storage_path(self) -> Path:
        """上传文件的存放目录。相对路径按 backend 目录解释，不受启动时所在目录影响。"""
        if self.storage_root.is_absolute():
            return self.storage_root
        return BACKEND_DIR / self.storage_root


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
