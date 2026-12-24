"""AI 通道：密钥加密、CRUD、主通道唯一、连通性测试。httpx 用 MockTransport，不调真实服务。"""

import base64

import httpx
import pytest
from sqlalchemy import select

from app.ai import client as ai_client
from app.ai import crypto
from app.core.config import get_settings
from app.models import AiModelConfig, AiUsageLog, AuditLog
from tests.conftest import bearer, login, make_user

MODELS = "/api/v1/admin/ai-models"
MASTER = "test-master-key-0123456789"


@pytest.fixture(autouse=True)
def _router_and_master(monkeypatch):
    """main.py 由协调者整合路由；整合前测试自己把路由挂上，整合后不重复挂。"""
    from app.api import admin_extra
    from app.main import app

    if not any(getattr(route, "path", "").startswith(MODELS) for route in app.routes):
        app.include_router(admin_extra.router, prefix="/api/v1")
    monkeypatch.setattr(get_settings(), "ai_master_key", MASTER)
    yield
    ai_client.TRANSPORT = None


def make_admin(client, db):
    admin = make_user(db, "admin", role="admin")
    return admin, bearer(login(client, "admin", "password123"))


def channel_body(**overrides) -> dict:
    body = {
        "name": "主通道",
        "provider": "openai",
        "model": "vision-1",
        "capability": "vision",
        "base_url": "https://example.invalid/v1",
        "api_key": "sk-secret-1234",
        "is_primary": True,
        "priority": 1,
        "enabled": True,
    }
    body.update(overrides)
    return body


# ---------------------------------------------------------------- 密钥加密


def test_crypto_round_trip_and_nonce_format():
    enc, nonce = crypto.encrypt_api_key("sk-secret-1234", MASTER)
    assert len(nonce) == 24 and all(c in "0123456789abcdef" for c in nonce)  # 12 字节的 hex
    assert "sk-secret" not in enc
    assert crypto.decrypt_api_key(enc, nonce, MASTER) == "sk-secret-1234"
    assert crypto.api_key_last4(enc, nonce, MASTER) == "1234"
    enc2, nonce2 = crypto.encrypt_api_key("sk-secret-1234", MASTER)
    assert (enc2, nonce2) != (enc, nonce)  # 每次随机 nonce，密文不一样


def test_crypto_base64_master_key_and_wrong_key():
    master = base64.b64encode(bytes(range(32))).decode()
    enc, nonce = crypto.encrypt_api_key("sk-abc", master)
    assert crypto.decrypt_api_key(enc, nonce, master) == "sk-abc"
    with pytest.raises(crypto.AiCryptoError):
        crypto.decrypt_api_key(enc, nonce, "another-master-key")
    assert crypto.api_key_last4(enc, nonce, "another-master-key") is None


def test_crypto_missing_master_key():
    with pytest.raises(crypto.AiCryptoError):
        crypto.encrypt_api_key("sk-abc", "")
    assert crypto.api_key_last4("AAAA", "00" * 12, "") is None


# ---------------------------------------------------------------- CRUD


def test_create_list_and_response_never_contains_key(client, db):
    _, headers = make_admin(client, db)
    created = client.post(MODELS, headers=headers, json=channel_body())
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["api_key_last4"] == "1234"
    assert "sk-secret" not in created.text
    assert "api_key_enc" not in body and "api_key" not in body

    row = db.scalar(select(AiModelConfig))
    assert row.api_key_enc != "sk-secret-1234" and "sk-secret" not in row.api_key_enc  # 库里是密文
    assert len(row.api_key_nonce) == 24

    listed = client.get(MODELS, headers=headers).json()
    assert listed["total"] == 1
    assert listed["items"][0]["api_key_last4"] == "1234"
    assert "sk-secret" not in str(listed)


def test_primary_is_unique(client, db):
    _, headers = make_admin(client, db)
    first = client.post(MODELS, headers=headers, json=channel_body(name="一")).json()
    second = client.post(MODELS, headers=headers, json=channel_body(name="二", api_key="sk-other-9876")).json()
    items = client.get(MODELS, headers=headers).json()["items"]
    assert [(i["name"], i["is_primary"]) for i in items] == [("二", True), ("一", False)]

    # 把第一个重新设为主通道，第二个自动清掉
    client.patch(f"{MODELS}/{first['id']}", headers=headers, json={"is_primary": True})
    flags = {i["id"]: i["is_primary"] for i in client.get(MODELS, headers=headers).json()["items"]}
    assert flags == {first["id"]: True, second["id"]: False}


def test_patch_without_api_key_keeps_key(client, db):
    _, headers = make_admin(client, db)
    created = client.post(MODELS, headers=headers, json=channel_body()).json()
    patched = client.patch(f"{MODELS}/{created['id']}", headers=headers, json={"priority": 9, "enabled": False})
    assert patched.status_code == 200, patched.text
    assert patched.json()["api_key_last4"] == "1234"  # 没填密钥就不改
    assert (patched.json()["priority"], patched.json()["enabled"]) == (9, False)

    replaced = client.patch(f"{MODELS}/{created['id']}", headers=headers, json={"api_key": "sk-new-5555"})
    assert replaced.json()["api_key_last4"] == "5555"
    row = db.get(AiModelConfig, created["id"])
    assert crypto.decrypt_api_key(row.api_key_enc, row.api_key_nonce, MASTER) == "sk-new-5555"


def test_delete_with_usage_is_conflict(client, db):
    admin, headers = make_admin(client, db)
    created = client.post(MODELS, headers=headers, json=channel_body()).json()
    db.add(AiUsageLog(user_id=admin.id, model_config_id=created["id"], purpose="extract", ok=True, latency_ms=10))
    db.commit()
    refused = client.delete(f"{MODELS}/{created['id']}", headers=headers)
    assert refused.status_code == 409
    assert "停用" in refused.json()["message"]

    other = client.post(MODELS, headers=headers, json=channel_body(name="没用过", is_primary=False)).json()
    assert client.delete(f"{MODELS}/{other['id']}", headers=headers).status_code == 204
    assert client.get(MODELS, headers=headers).json()["total"] == 1


def test_create_without_master_key_fails(client, db, monkeypatch):
    _, headers = make_admin(client, db)
    monkeypatch.setattr(get_settings(), "ai_master_key", "")
    refused = client.post(MODELS, headers=headers, json=channel_body())
    assert refused.status_code == 503
    assert "AI_MASTER_KEY" in refused.json()["message"]
    assert db.scalar(select(AiModelConfig.id)) is None  # 不能把明文存进去


def test_last4_null_and_test_errors_without_master_key(client, db, monkeypatch):
    _, headers = make_admin(client, db)
    created = client.post(MODELS, headers=headers, json=channel_body()).json()
    monkeypatch.setattr(get_settings(), "ai_master_key", "")
    listed = client.get(MODELS, headers=headers).json()["items"]
    assert listed[0]["api_key_last4"] is None
    tested = client.post(f"{MODELS}/{created['id']}/test", headers=headers).json()
    assert tested["ok"] is False and "AI_MASTER_KEY" in tested["error"]


def test_validation_and_permissions(client, db):
    _, headers = make_admin(client, db)
    bad = client.post(MODELS, headers=headers, json=channel_body(capability="audio"))
    assert bad.status_code == 400
    bad_url = client.post(MODELS, headers=headers, json=channel_body(base_url="example.invalid"))
    assert bad_url.status_code == 400
    assert client.patch(f"{MODELS}/999", headers=headers, json={"name": "x"}).status_code == 404

    make_user(db, "fin", role="finance")
    finance = bearer(login(client, "fin", "password123"))
    assert client.get(MODELS, headers=finance).status_code == 403  # AI 通道仅管理员
    assert client.post(MODELS, headers=finance, json=channel_body()).status_code == 403
    assert client.get(MODELS).status_code == 401


def test_actions_are_audited_without_key(client, db):
    admin, headers = make_admin(client, db)
    created = client.post(MODELS, headers=headers, json=channel_body()).json()
    client.patch(f"{MODELS}/{created['id']}", headers=headers, json={"api_key": "sk-new-5555"})
    client.delete(f"{MODELS}/{created['id']}", headers=headers)
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id)).all()
    assert [(r.actor_id, r.action, r.entity_type, r.entity_id) for r in rows] == [
        (admin.id, "ai_model.create", "ai_model", created["id"]),
        (admin.id, "ai_model.update", "ai_model", created["id"]),
        (admin.id, "ai_model.delete", "ai_model", created["id"]),
    ]
    assert "sk-" not in str([r.detail for r in rows])  # 审计里不留密钥
    assert rows[1].detail["api_key_changed"] is True


# ---------------------------------------------------------------- 连通性测试


def test_connection_test_success_and_failure(client, db, monkeypatch):
    _, headers = make_admin(client, db)
    created = client.post(MODELS, headers=headers, json=channel_body()).json()
    seen = {}

    def ok_handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"data": []})

    monkeypatch.setattr(ai_client, "TRANSPORT", httpx.MockTransport(ok_handler))
    result = client.post(f"{MODELS}/{created['id']}/test", headers=headers).json()
    assert result["ok"] is True and result["error"] is None and result["model"] == "vision-1"
    assert seen["url"] == "https://example.invalid/v1/models"
    assert seen["auth"] == "Bearer sk-secret-1234"  # 解密后的密钥只发给通道本身

    monkeypatch.setattr(ai_client, "TRANSPORT", httpx.MockTransport(lambda req: httpx.Response(401, text="bad key")))
    result = client.post(f"{MODELS}/{created['id']}/test", headers=headers).json()
    assert result["ok"] is False and "401" in result["error"]

    def boom(request):
        raise httpx.ConnectError("refused", request=request)

    monkeypatch.setattr(ai_client, "TRANSPORT", httpx.MockTransport(boom))
    result = client.post(f"{MODELS}/{created['id']}/test", headers=headers).json()
    assert result["ok"] is False and result["error"]

    # 测试不记用量、不记审计
    assert db.scalar(select(AiUsageLog.id)) is None
    actions = [r.action for r in db.scalars(select(AuditLog))]
    assert actions == ["ai_model.create"]


def test_connection_test_falls_back_to_chat(client, db, monkeypatch):
    """服务商没有 /models 接口（404）时，用最小 chat 探活。"""
    _, headers = make_admin(client, db)
    created = client.post(MODELS, headers=headers, json=channel_body()).json()

    def handler(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(404, text="not found")
        return httpx.Response(200, json={"choices": [{"message": {"content": "pong"}}], "usage": {"prompt_tokens": 1}})

    monkeypatch.setattr(ai_client, "TRANSPORT", httpx.MockTransport(handler))
    result = client.post(f"{MODELS}/{created['id']}/test", headers=headers).json()
    assert result["ok"] is True
