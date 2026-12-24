"""账号管理接口和审计日志。"""

import io

from sqlalchemy import select
from starlette.datastructures import UploadFile

from app.models import AuditLog, User
from app.services.uploads import ingest
from tests.conftest import bearer, login, make_user, run_worker
from tests.factories import esh_pdf, photo

ADMIN_PASSWORD = "adminpass1"
USERS = "/api/v1/admin/users"


def new_user(username: str, **overrides) -> dict:
    data = {"username": username, "password": "password123", "name": "李四", "role": "employee"}
    data.update(overrides)
    return data


def make_admin(client, db) -> tuple[User, dict]:
    """建一个管理员并登录，返回（管理员，带令牌的请求头）。"""
    admin = make_user(db, "admin", ADMIN_PASSWORD, role="admin")
    return admin, bearer(login(client, "admin", ADMIN_PASSWORD))


def test_create_list_and_search(client, db):
    _, headers = make_admin(client, db)

    created = client.post(USERS, headers=headers, json=new_user("Li.Si", department="销售部"))
    assert created.status_code == 201, created.text
    assert created.json()["username"] == "li.si"  # 账号统一转小写
    assert created.json()["department"] == "销售部"

    dup = client.post(USERS, headers=headers, json=new_user("li.si"))
    assert dup.status_code == 409
    assert dup.json()["code"] == "STATE_CONFLICT"
    bad_role = client.post(USERS, headers=headers, json=new_user("wang", role="boss"))
    assert bad_role.status_code == 400
    assert bad_role.json()["code"] == "VALIDATION_FAILED"
    short = client.post(USERS, headers=headers, json=new_user("wang", password="123"))
    assert short.status_code == 400
    assert db.scalar(select(User.id).where(User.username == "wang")) is None  # 没建成的账号不留半截数据

    assert client.post(USERS, headers=headers, json=new_user("wang", name="王五", role="finance")).status_code == 201

    everything = client.get(USERS, headers=headers).json()
    assert everything["total"] == 3
    assert [u["username"] for u in everything["items"]] == ["admin", "li.si", "wang"]
    by_role = client.get(USERS, headers=headers, params={"role": "finance"}).json()
    assert [u["username"] for u in by_role["items"]] == ["wang"]
    by_name = client.get(USERS, headers=headers, params={"q": "李"}).json()
    assert [u["username"] for u in by_name["items"]] == ["li.si"]
    assert client.get(USERS, headers=headers, params={"q": "赵"}).json()["items"] == []
    paged = client.get(USERS, headers=headers, params={"page": 1, "page_size": 2}).json()
    assert len(paged["items"]) == 2
    assert paged["total"] == 3
    assert all(user["invoice_count"] == 0 for user in everything["items"])  # 这几个人都还没有发票


def test_user_list_counts_each_users_invoices(client, db, storage):
    """账号列表里的发票数：这个人的发票张数，没有发票的是 0，停用的账号也照常统计。"""
    _, headers = make_admin(client, db)
    created = client.post(USERS, headers=headers, json=new_user("zhang")).json()
    user = db.get(User, created["id"])
    task = ingest(
        db,
        user,
        storage,
        [UploadFile(file=io.BytesIO(data), filename=name) for name, data in [("a.pdf", esh_pdf()), ("b.jpg", photo())]],
    )
    client.post(USERS, headers=headers, json=new_user("li"))
    client.patch(f"{USERS}/{user.id}", headers=headers, json={"is_active": False})
    run_worker(db, storage)
    assert task.status == "done"

    rows = {row["username"]: row["invoice_count"] for row in client.get(USERS, headers=headers).json()["items"]}
    assert rows == {"admin": 0, "zhang": 2, "li": 0}


def test_update_user(client, db):
    admin, headers = make_admin(client, db)
    user = make_user(db, "zhang", "password123")
    url = f"{USERS}/{user.id}"

    renaming = {"name": "张三丰", "department": "财务部", "job_title": "会计", "role": "finance"}
    ok = client.patch(url, headers=headers, json=renaming)
    assert ok.status_code == 200, ok.text
    assert {k: ok.json()[k] for k in renaming} == renaming

    user.storage_used_bytes = 200 * 1024 * 1024
    db.commit()
    low = client.patch(url, headers=headers, json={"storage_quota_bytes": 100 * 1024 * 1024})
    assert low.status_code == 400  # 配额不能低于已用空间

    assert client.patch(f"{USERS}/{admin.id}", headers=headers, json={"is_active": False}).status_code == 400
    assert client.patch(f"{USERS}/{admin.id}", headers=headers, json={"role": "finance"}).status_code == 400

    token = login(client, "zhang", "password123")
    assert client.patch(url, headers=headers, json={"is_active": False}).status_code == 200
    assert client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 401  # 停用立即生效


def test_reset_password(client, db):
    _, headers = make_admin(client, db)
    user = make_user(db, "zhang", "password123")
    url = f"{USERS}/{user.id}/reset-password"

    assert client.post(url, headers=headers, json={"new_password": "123"}).status_code == 400
    login(client, "zhang", "password123")
    assert client.post(url, headers=headers, json={"new_password": "newpassword1"}).status_code == 200
    assert client.post("/api/v1/auth/refresh").status_code == 401  # 被重置的账号，已登录的会话全部失效
    assert client.post("/api/v1/auth/login", json={"username": "zhang", "password": "password123"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"username": "zhang", "password": "newpassword1"}).status_code == 200


def test_actions_are_audited(client, db):
    admin, headers = make_admin(client, db)

    created = client.post(USERS, headers=headers, json=new_user("zhang")).json()
    client.patch(f"{USERS}/{created['id']}", headers=headers, json={"name": "张三"})
    client.post(f"{USERS}/{created['id']}/reset-password", headers=headers, json={"new_password": "newpassword1"})

    rows = db.scalars(select(AuditLog).order_by(AuditLog.id)).all()
    assert [(r.actor_id, r.action, r.entity_type, r.entity_id) for r in rows] == [
        (admin.id, "user.create", "user", created["id"]),
        (admin.id, "user.update", "user", created["id"]),
        (admin.id, "user.reset_password", "user", created["id"]),
    ]
    assert rows[0].detail == {"username": "zhang", "role": "employee"}
    assert rows[1].detail == {"before": {"name": "李四"}, "after": {"name": "张三"}}
    assert "newpassword1" not in str(rows[2].detail)  # 审计里不留密码


def test_only_admin_can_manage(client, db):
    make_user(db, "emp", role="employee")
    make_user(db, "fin", role="finance")
    employee = bearer(login(client, "emp", "password123"))
    finance = bearer(login(client, "fin", "password123"))
    assert client.post(USERS, json=new_user("zhang")).status_code == 401
    assert client.get(USERS, headers=employee).status_code == 403
    assert client.post(USERS, headers=employee, json=new_user("zhang")).status_code == 403
    assert client.get(USERS, headers=finance).status_code == 403
    assert client.post(USERS, headers=finance, json=new_user("zhang")).status_code == 403


def test_unknown_user(client, db):
    _, headers = make_admin(client, db)
    missing = client.patch(f"{USERS}/999", headers=headers, json={"name": "无"})
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"
    reset = client.post(f"{USERS}/999/reset-password", headers=headers, json={"new_password": "newpassword1"})
    assert reset.status_code == 404


def test_new_user_must_change_password_before_anything_else(client, db):
    """管理员定的初始密码：本人第一次登录后只能看自己的信息、改密码、退出。"""
    _, headers = make_admin(client, db)
    created = client.post(USERS, headers=headers, json=new_user("zhang")).json()
    assert created["must_change_password"] is True

    fresh = bearer(login(client, "zhang", "password123"))
    assert client.get("/api/v1/auth/me", headers=fresh).json()["must_change_password"] is True
    blocked = client.get("/api/v1/invoices", headers=fresh)
    assert (blocked.status_code, blocked.json()["code"]) == (403, "PASSWORD_CHANGE_REQUIRED")
    upload = client.post(
        "/api/v1/imports", headers=fresh, files=[("files", ("a.pdf", io.BytesIO(b"%PDF-1.7"), "application/pdf"))]
    )
    assert upload.status_code == 403

    changed = client.post(
        "/api/v1/auth/change-password",
        headers=fresh,
        json={"old_password": "password123", "new_password": "newpassword1"},
    )
    assert changed.status_code == 200
    after = bearer(login(client, "zhang", "newpassword1"))
    assert client.get("/api/v1/auth/me", headers=after).json()["must_change_password"] is False
    assert client.get("/api/v1/invoices", headers=after).status_code == 200


def test_reset_password_must_be_changed_by_the_user(client, db):
    _, headers = make_admin(client, db)
    user = make_user(db, "zhang", "password123")
    assert user.must_change_password is False  # 一直在正常使用的账号不受影响
    assert client.get("/api/v1/invoices", headers=bearer(login(client, "zhang", "password123"))).status_code == 200

    reset = client.post(f"{USERS}/{user.id}/reset-password", headers=headers, json={"new_password": "resetpass1"})
    assert reset.status_code == 200
    after = bearer(login(client, "zhang", "resetpass1"))
    assert client.get("/api/v1/invoices", headers=after).status_code == 403
    client.post(
        "/api/v1/auth/change-password",
        headers=after,
        json={"old_password": "resetpass1", "new_password": "ownpass12"},
    )
    own = bearer(login(client, "zhang", "ownpass12"))
    assert client.get("/api/v1/invoices", headers=own).status_code == 200
