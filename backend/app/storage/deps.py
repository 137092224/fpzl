"""依赖注入用：整个应用共用一个存储对象，根目录来自配置 STORAGE_ROOT。"""

from functools import lru_cache

from app.core.config import get_settings
from app.storage.local import LocalStorage


@lru_cache
def get_storage() -> LocalStorage:
    return LocalStorage(get_settings().storage_path)
