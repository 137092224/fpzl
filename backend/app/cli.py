"""命令行工具。在 backend 目录下运行。

uv run python -m app.cli init                       初始化：升级表结构、建管理员账号、写入默认规则
uv run python -m app.cli create-user --username zhang --name 张三 --role employee
uv run python -m app.cli upgrade                    把数据库表结构升级到最新
uv run python -m app.cli export-openapi             把接口定义打印出来，前端据此生成类型

业务规则（公司抬头和税号、分类映射等）不在这里改，在后台的规则页上改（接口是 /admin/rules）。
"""

import argparse
import getpass
import json
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import User
from app.schemas.user import ROLES
from app.services import rules

BACKEND_DIR = Path(__file__).resolve().parents[1]


def alembic_config() -> Config:
    """不依赖当前目录，从哪里运行都能找到迁移脚本。"""
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return cfg


def _read_password(args, field: str, fallback: str | None = None) -> str:
    """密码来源依次是：命令行参数、兜底值（配置文件）、交互输入。"""
    password = getattr(args, field, None) or fallback
    if password:
        return password
    first = getpass.getpass("请输入密码（至少 8 位）：")
    if len(first) < 8:
        raise SystemExit("密码至少 8 位")
    if getpass.getpass("请再输入一次：") != first:
        raise SystemExit("两次输入不一致")
    return first


def admin_exists(db: Session) -> bool:
    return db.scalar(select(User.id).where(User.username == "admin")) is not None


def init_db(db: Session, *, admin_password: str, admin_name: str | None, department: str | None) -> tuple[bool, int]:
    """建管理员账号（已存在则跳过，不改密码）并补齐缺失的默认规则。返回（是否新建了管理员，新增规则条数）。"""
    admin = db.scalar(select(User).where(User.username == "admin"))
    created = admin is None
    if admin is None:
        admin = User(
            username="admin",
            password_hash=hash_password(admin_password),
            name=admin_name or "管理员",
            department=department or "信息中心",
            role="admin",
            must_change_password=True,  # 初始密码来自配置，首次登录必须改
        )
        db.add(admin)
        db.flush()
    added = rules.seed(db, admin.id)
    db.commit()
    return created, added


def add_user(
    db: Session, *, username: str, name: str, role: str, password: str, department=None, job_title=None
) -> User:
    """命令行建账号。账号已存在时抛 ValueError，由调用方转成提示。"""
    username = username.strip().lower()
    if db.scalar(select(User.id).where(User.username == username)):
        raise ValueError(f"账号 {username} 已存在")
    user = User(
        username=username,
        password_hash=hash_password(password),
        name=name,
        department=department,
        job_title=job_title,
        role=role,
        must_change_password=True,
    )
    db.add(user)
    db.commit()
    return user


def cmd_init(args) -> None:
    command.upgrade(alembic_config(), "head")  # 先保证表结构是最新的，重复执行没有副作用
    settings = get_settings()
    with SessionLocal() as db:
        password = "" if admin_exists(db) else _read_password(args, "admin_password", settings.admin_initial_password)
        created, added = init_db(db, admin_password=password, admin_name=args.admin_name, department=args.department)
        company_name = (rules.get_rule(db, "company.info").get("name") or "").strip()
    print("已创建管理员账号 admin" if created else "管理员账号 admin 已存在，跳过")
    print(f"默认规则已就绪，本次新增 {added} 条")
    if created and not args.admin_password and settings.admin_initial_password:
        print("初始密码取自配置项 ADMIN_INITIAL_PASSWORD。首次登录后请修改密码，并把配置里的这一项删掉")
    if not company_name:
        print("公司抬头还没填：登录后台，在规则页填公司全称和税号。不填的话发票的抬头校验不起作用")


def cmd_create_user(args) -> None:
    if args.role not in ROLES:
        raise SystemExit("角色只能是 employee、finance、admin")
    try:
        with SessionLocal() as db:
            add_user(
                db,
                username=args.username,
                name=args.name,
                role=args.role,
                password=_read_password(args, "password"),
                department=args.department,
                job_title=args.job_title,
            )
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(f"已创建账号 {args.username}（{args.name}，{args.role}）")


def cmd_upgrade(args) -> None:
    command.upgrade(alembic_config(), "head")
    print("数据库表结构已是最新")


def cmd_export_openapi(_: argparse.Namespace) -> None:
    """把接口定义（OpenAPI JSON）打印到标准输出。前端据此生成类型，不用手写。不连数据库。"""
    from app.main import app

    sys.stdout.reconfigure(encoding="utf-8")  # Windows 上管道输出默认不是 UTF-8，中文说明会变乱码
    json.dump(app.openapi(), sys.stdout, ensure_ascii=False, indent=2)


def main() -> None:
    parser = argparse.ArgumentParser(prog="zpt", description="智票通管理命令")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="初始化：升级表结构、建管理员账号、写入默认规则")
    p.add_argument("--admin-password", help="管理员密码，不填则交互输入")
    p.add_argument("--admin-name", help="管理员显示名")
    p.add_argument("--department", help="所属部门")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("create-user", help="创建账号")
    p.add_argument("--username", required=True)
    p.add_argument("--name", required=True, help="姓名")
    p.add_argument("--role", default="employee", choices=ROLES)
    p.add_argument("--department")
    p.add_argument("--job-title")
    p.add_argument("--password", help="密码，不填则交互输入")
    p.set_defaults(func=cmd_create_user)

    p = sub.add_parser("upgrade", help="升级数据库表结构")
    p.set_defaults(func=cmd_upgrade)

    p = sub.add_parser("export-openapi", help="把接口定义打印到标准输出（OpenAPI JSON），前端据此生成类型")
    p.set_defaults(func=cmd_export_openapi)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
