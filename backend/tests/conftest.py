"""测试夹具：用独立的测试库 zpt_test，每个用例开始前清空所有表。需要本机的开发数据库在运行。"""

import io
import os
import re
import shutil
import tempfile
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
# 走应用自己的存储依赖的用例，会按配置里的目录存文件。把它指到一个临时目录，测试不会碰开发环境的 backend/data。
# 这个目录在整轮测试结束后删掉，免得每跑一次就在临时目录里留一个
TEMP_STORAGE = Path(tempfile.mkdtemp(prefix="zpt-test-"))
os.environ.setdefault("COOKIE_SECURE", "false")
os.environ.setdefault("STORAGE_ROOT", str(TEMP_STORAGE))
os.environ.setdefault("LOG_LEVEL", "WARNING")

from app.api import auth as auth_api  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import get_db, get_session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.storage.deps import get_storage  # noqa: E402
from app.storage.local import LocalStorage  # noqa: E402
from app.worker import loop as worker  # noqa: E402

TEST_DB = os.environ.get("ZPT_TEST_DB", "zpt_test").strip() or "zpt_test"
if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", TEST_DB):
    raise RuntimeError(f"非法的 ZPT_TEST_DB 库名：{TEST_DB!r}，只能包含字母、数字和下划线")
ALL_TABLES = ", ".join(f'"{name}"' for name in Base.metadata.tables)


@pytest.fixture(scope="session", autouse=True)
def remove_temp_storage():
    yield
    shutil.rmtree(TEMP_STORAGE, ignore_errors=True)


@pytest.fixture(scope="session")
def engine():
    """建测试库（不存在时）并把表结构升到最新。"""
    base_url = make_url(get_settings().database_url)
    admin_engine = create_engine(base_url.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool)
    with admin_engine.connect() as conn:
        exists = conn.scalar(text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": TEST_DB})
        if not exists:
            conn.execute(
                text(f"CREATE DATABASE {TEST_DB} ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C' TEMPLATE template0")
            )
    admin_engine.dispose()

    test_engine = create_engine(base_url.set(database=TEST_DB), poolclass=NullPool)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    with test_engine.begin() as connection:
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "head")
    yield test_engine
    test_engine.dispose()


@pytest.fixture
def db(engine):
    """一个干净的数据库和一个会话。接口和测试代码共用这个会话。"""
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {ALL_TABLES} RESTART IDENTITY CASCADE"))
    auth_api._failures.clear()
    with sessionmaker(bind=engine, expire_on_commit=False)() as session:
        yield session


@pytest.fixture
def storage(tmp_path) -> LocalStorage:
    """每个用例一个空的存储目录。"""
    return LocalStorage(tmp_path / "storage")


@pytest.fixture
def client(db, engine, storage):
    def override_get_db():
        yield db

    test_sessions = sessionmaker(bind=engine, expire_on_commit=False)
    overrides = {get_db: override_get_db, get_storage: lambda: storage, get_session_factory: lambda: test_sessions}
    app.dependency_overrides.update(overrides)
    with TestClient(app) as c:
        yield c
    for dependency in overrides:
        app.dependency_overrides.pop(dependency, None)


def make_user(
    db, username: str, password: str = "password123", role: str = "employee", name: str | None = None
) -> User:
    user = User(
        username=username,
        password_hash=hash_password(password),
        name=name or username,
        role=role,
        department="测试部",
    )
    db.add(user)
    db.commit()
    return user


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def login(client, username: str, password: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def upload(client, headers, files: list[tuple[str, bytes]], expect: int = 202):
    """调上传接口。files 是（文件名, 内容）的列表。"""
    parts = [("files", (name, io.BytesIO(data), "application/octet-stream")) for name, data in files]
    resp = client.post("/api/v1/imports", headers=headers, files=parts)
    assert resp.status_code == expect, resp.text
    return resp


def run_worker(db, storage) -> list[int]:
    """把排队的导入任务全部处理完，返回处理过的任务号。"""
    processed = []
    while (task_id := worker.run_once(db, storage)) is not None:
        processed.append(task_id)
    return processed
