"""登录、续期、退出、锁定、改密码、角色权限。"""

import time

import httpx
from fastapi.testclient import TestClient

from app.api import auth as auth_api
from app.core.config import get_settings
from app.main import app
from tests.conftest import bearer, login, make_user

LOGIN = "/api/v1/auth/login"


def test_health(client):
    assert client.get("/api/v1/health").json() == {"status": "ok"}


def test_framework_errors_use_the_same_envelope(client):
    missing = client.get("/api/v1/no-such-route")
    assert missing.status_code == 404
    assert missing.json() == {"code": "NOT_FOUND", "message": "接口不存在", "detail": {}}
    wrong_method = client.delete("/api/v1/health")
    assert wrong_method.status_code == 405
    assert wrong_method.json()["code"] == "METHOD_NOT_ALLOWED"


def test_login_me_logout(client, db):
    make_user(db, "zhang", "password123", name="张三")
    resp = client.post("/api/v1/auth/login", json={"username": "Zhang ", "password": "password123"})  # 账号不分大小写
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    assert resp.json()["token_type"] == "bearer"
    assert resp.json()["expires_in"] == 15 * 60
    assert resp.json()["user"] == {
        "id": resp.json()["user"]["id"],
        "username": "zhang",
        "name": "张三",
        "department": "测试部",
        "job_title": None,
        "role": "employee",
        "storage_quota_bytes": 1073741824,
        "storage_used_bytes": 0,
        "must_change_password": False,
    }

    me = client.get("/api/v1/auth/me", headers=bearer(token))
    assert me.status_code == 200
    assert me.json()["name"] == "张三"

    assert client.post("/api/v1/auth/logout").status_code == 200
    assert client.post("/api/v1/auth/refresh").status_code == 401  # 退出后刷新令牌已作废


def test_wrong_password_locks_account(client, db):
    make_user(db, "zhang", "password123")
    for _ in range(5):
        bad = client.post("/api/v1/auth/login", json={"username": "zhang", "password": "wrong"})
        assert bad.status_code == 401
        assert bad.json()["code"] == "AUTH_FAILED"
    locked = client.post("/api/v1/auth/login", json={"username": "zhang", "password": "password123"})
    assert locked.status_code == 429
    assert locked.json()["code"] == "AUTH_LOCKED"
    assert 0 < locked.json()["detail"]["retry_after_seconds"] <= 5 * 60


def test_lock_only_counts_failures_inside_window():
    auth_api._failures.clear()
    now = time.monotonic()
    auth_api._failures["someone"].extend([now - 400] * 5)  # 五次失败都在 5 分钟窗口之外
    assert auth_api._locked_for("someone", 5, 300, now) == 0
    auth_api._failures["someone"].extend([now - 10] * 5)
    assert 280 <= auth_api._locked_for("someone", 5, 300, now) <= 290
    auth_api._failures.clear()


def test_lock_is_scoped_to_the_source(client, db):
    """同一个账号从一个来源连续失败，只锁这个来源：攻击者自己被挡住，别人锁不死这个员工。"""
    make_user(db, "zhang", "password123")
    attacker = TestClient(app, client=("10.0.0.9", 5000))
    for _ in range(get_settings().login_max_failures):
        assert attacker.post(LOGIN, json={"username": "zhang", "password": "wrong"}).status_code == 401
    assert attacker.post(LOGIN, json={"username": "zhang", "password": "password123"}).status_code == 429
    # 本人从自己的机器登录，不受影响
    assert client.post(LOGIN, json={"username": "zhang", "password": "password123"}).status_code == 200


def test_one_source_spraying_many_accounts_gets_locked(client, db):
    """同一个来源换着账号名试：每个账号都没到 5 次，但这个来源累计到上限就被锁。"""
    attacker = TestClient(app, client=("10.0.0.8", 5000))
    for index in range(get_settings().login_max_failures_per_ip):
        assert attacker.post(LOGIN, json={"username": f"nobody{index}", "password": "wrong"}).status_code == 401
    assert attacker.post(LOGIN, json={"username": "nobody9", "password": "wrong"}).status_code == 429
    # 别的来源不受影响
    assert client.post(LOGIN, json={"username": "nobody9", "password": "wrong"}).status_code == 401


def test_failure_counter_does_not_grow_without_bound():
    """有人换着账号名反复试错：记下的账号名超过上限时，窗口外的旧记录清掉，窗口内的留着。"""
    auth_api._failures.clear()
    now = time.monotonic()
    auth_api._failures["fresh"].append(now - 1)
    for i in range(auth_api.MAX_TRACKED + 50):
        auth_api._failures[f"nobody{i}"].append(now - 10000)
    auth_api._sweep_stale()
    assert list(auth_api._failures) == ["fresh"]
    auth_api._failures["another"].append(now - 10000)
    auth_api._sweep_stale()  # 没超过上限就不动
    assert sorted(auth_api._failures) == ["another", "fresh"]
    auth_api._failures.clear()


def test_refresh_rotates_token(client, db):
    make_user(db, "zhang", "password123")
    client.post("/api/v1/auth/login", json={"username": "zhang", "password": "password123"})
    old = client.cookies.get("zpt_refresh")
    assert old

    first = client.post("/api/v1/auth/refresh")
    assert first.status_code == 200
    assert client.cookies.get("zpt_refresh") != old  # 每次续期都换新令牌

    client.cookies = httpx.Cookies()
    client.cookies.set("zpt_refresh", old)
    reused = client.post("/api/v1/auth/refresh")  # 旧令牌再用应当被拒
    assert reused.status_code == 401


def test_inactive_user_cannot_login(client, db):
    user = make_user(db, "zhang", "password123")
    user.is_active = False
    db.commit()
    resp = client.post("/api/v1/auth/login", json={"username": "zhang", "password": "password123"})
    assert resp.status_code == 401


def test_change_password(client, db):
    make_user(db, "zhang", "password123")
    client.post("/api/v1/auth/login", json={"username": "zhang", "password": "password123"})
    token = client.post("/api/v1/auth/refresh").json()["access_token"]
    headers = bearer(token)
    change = "/api/v1/auth/change-password"

    wrong_old = client.post(change, headers=headers, json={"old_password": "nope", "new_password": "newpassword1"})
    assert wrong_old.status_code == 400
    same_password = {"old_password": "password123", "new_password": "password123"}
    unchanged = client.post(change, headers=headers, json=same_password)
    assert unchanged.status_code == 400
    too_short = client.post(change, headers=headers, json={"old_password": "password123", "new_password": "123"})
    assert too_short.status_code == 400

    ok = client.post(change, headers=headers, json={"old_password": "password123", "new_password": "newpassword1"})
    assert ok.status_code == 200
    assert client.post("/api/v1/auth/refresh").status_code == 401  # 其他地方的登录全部失效
    assert client.post("/api/v1/auth/login", json={"username": "zhang", "password": "password123"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"username": "zhang", "password": "newpassword1"}).status_code == 200


def test_requires_login(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me", headers=bearer("not-a-token")).status_code == 401


def test_role_hierarchy(client, db):
    make_user(db, "emp", role="employee")
    make_user(db, "fin", role="finance")
    make_user(db, "adm", role="admin")
    admin_users = "/api/v1/admin/users"
    assert client.get(admin_users, headers=bearer(login(client, "emp", "password123"))).status_code == 403
    assert client.get(admin_users, headers=bearer(login(client, "fin", "password123"))).status_code == 403
    assert client.get(admin_users, headers=bearer(login(client, "adm", "password123"))).status_code == 200


def test_login_error_does_not_reveal_account(client, db):
    make_user(db, "zhang", "password123")
    missing = client.post("/api/v1/auth/login", json={"username": "nobody", "password": "x"})
    wrong = client.post("/api/v1/auth/login", json={"username": "zhang", "password": "x"})
    assert missing.status_code == wrong.status_code == 401
    assert missing.json() == wrong.json()
