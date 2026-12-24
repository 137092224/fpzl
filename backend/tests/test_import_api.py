"""导入接口：上传、任务状态、结果、进度推送、权限、请求体上限。"""

import asyncio
import inspect
import io
import json

from sqlalchemy.orm import sessionmaker
from starlette.datastructures import UploadFile

from app.api.deps import stream_user
from app.api.imports import event_stream, import_events
from app.core.config import get_settings
from app.services import rules
from app.services.uploads import ingest
from tests.conftest import bearer, login, make_user, run_worker, upload
from tests.factories import esh_pdf, photo, zip_of

BASE = "/api/v1/imports"


def test_upload_then_worker_processes(client, db, storage):
    make_user(db, "zhang")
    headers = bearer(login(client, "zhang", "password123"))
    pdf, jpg = esh_pdf(), photo()
    resp = upload(client, headers, [("a.pdf", pdf), ("c.jpg", jpg)])
    task = resp.json()
    assert (task["status"], task["total_count"], task["done_count"], task["counts"]) == ("queued", 2, 0, {})

    assert run_worker(db, storage)

    current = client.get(f"{BASE}/{task['id']}", headers=headers).json()
    assert (current["status"], current["done_count"], current["counts"]) == ("done", 2, {"ok": 1, "review": 1})
    items = client.get(f"{BASE}/{task['id']}/items", headers=headers).json()
    assert (items["total"], [i["file_name"] for i in items["items"]]) == (2, ["a.pdf", "c.jpg"])
    assert [i["result"] for i in items["items"]] == ["ok", "review"]
    assert items["items"][0]["invoice_id"] and items["items"][1]["invoice_id"]
    only_review = client.get(f"{BASE}/{task['id']}/items", headers=headers, params={"result": "review"}).json()
    assert [i["file_name"] for i in only_review["items"]] == ["c.jpg"]
    # 文件原件能通过发票接口取回（权限在发票接口里管）
    invoice_id = items["items"][0]["invoice_id"]
    file_resp = client.get(f"/api/v1/invoices/{invoice_id}/file?kind=pdf", headers=headers)
    assert file_resp.status_code == 200 and file_resp.content == pdf


def test_upload_zip(client, db, storage):
    rules.seed(db, make_user(db, "zhang").id)
    headers = bearer(login(client, "zhang", "password123"))
    archive = zip_of({"发票/a.pdf": esh_pdf(), "x.jpg": photo()})
    task = upload(client, headers, [("all.zip", archive)]).json()
    assert (task["total_count"], task["status"]) == (2, "queued")
    run_worker(db, storage)
    items = client.get(f"{BASE}/{task['id']}/items", headers=headers).json()["items"]
    assert sorted((i["file_name"], i["result"]) for i in items) == [("a.pdf", "ok"), ("x.jpg", "review")]


def test_rejected_files_are_reported_without_running_the_worker(client, db):
    make_user(db, "zhang")
    headers = bearer(login(client, "zhang", "password123"))
    task = upload(client, headers, [("notes.txt", b"hello")]).json()
    assert (task["status"], task["total_count"], task["done_count"]) == ("done", 1, 1)
    item = client.get(f"{BASE}/{task['id']}/items", headers=headers).json()["items"][0]
    assert (item["file_name"], item["result"]) == ("notes.txt", "parse_failed")
    assert "不支持的文件类型" in item["message"]


def test_progress_events(client, db, storage):
    make_user(db, "zhang")
    headers = bearer(login(client, "zhang", "password123"))
    task = upload(client, headers, [("a.pdf", esh_pdf())]).json()
    run_worker(db, storage)
    with client.stream("GET", f"{BASE}/{task['id']}/events", headers=headers) as resp:
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        body = "".join(resp.iter_text())
    lines = body.splitlines()
    assert [line for line in lines if line.startswith("event:")] == ["event: item", "event: progress", "event: done"]
    done = json.loads(next(line for line in reversed(lines) if line.startswith("data:"))[5:])
    assert (done["status"], done["total_count"], done["done_count"]) == ("done", 1, 1)


def test_events_endpoint_does_not_hold_a_request_scoped_session():
    """进度推送的响应要发很久：不能注入跟着请求走的数据库会话，也不能用普通接口的当前用户依赖。

    框架是在依赖的退出栈里等响应发完的，会话开着就等于一直占着连接池里的一个连接；
    连接池只有 5+10 个，同时开几个进度窗就会把池占满，别的请求全部排队。
    """
    params = inspect.signature(import_events).parameters
    assert "db" not in params
    assert params["user"].annotation.__metadata__[0].dependency is stream_user


def test_events_stop_when_the_client_disconnects(engine, db, storage):
    user = make_user(db, "zhang")
    upload = UploadFile(file=io.BytesIO(esh_pdf()), filename="a.pdf")
    task = ingest(db, user, storage, [upload])  # 没有 worker 来处理，任务一直是排队中

    async def collect():
        polls = []

        async def disconnected():
            polls.append(1)
            return len(polls) >= 3  # 第三次询问时断开

        sessions = sessionmaker(bind=engine, expire_on_commit=False)
        return [event async for event in event_stream(task.id, sessions, disconnected, interval=0.01)]

    events = asyncio.run(collect())
    assert [event.splitlines()[0] for event in events] == ["event: progress"]
    progress = json.loads(events[0].split("data: ", 1)[1])
    assert (progress["status"], progress["done_count"]) == ("queued", 0)


def test_tasks_are_private_to_their_owner(client, db):
    make_user(db, "zhang")
    make_user(db, "li")
    make_user(db, "fin", role="finance")
    task = upload(client, bearer(login(client, "zhang", "password123")), [("a.pdf", esh_pdf())]).json()
    stranger = bearer(login(client, "li", "password123"))
    assert client.get(f"{BASE}/{task['id']}", headers=stranger).status_code == 403
    assert client.get(f"{BASE}/{task['id']}/items", headers=stranger).status_code == 403
    finance = bearer(login(client, "fin", "password123"))
    assert client.get(f"{BASE}/{task['id']}", headers=finance).status_code == 200
    assert client.get(f"{BASE}/{task['id']}", headers=bearer(login(client, "zhang", "password123"))).status_code == 200


def test_unknown_task(client, db):
    headers = bearer(login(client, make_user(db, "zhang").username, "password123"))
    missing = client.get(f"{BASE}/9999", headers=headers)
    assert missing.status_code == 404 and missing.json()["code"] == "NOT_FOUND"


def test_upload_needs_login_and_files(client, db):
    assert client.post(BASE, files=[("files", ("a.pdf", io.BytesIO(esh_pdf())))]).status_code == 401
    headers = bearer(login(client, make_user(db, "zhang").username, "password123"))
    empty = client.post(BASE, headers=headers, files=[])
    assert empty.status_code == 400 and empty.json()["code"] == "VALIDATION_FAILED"


def test_body_size_limits(client, db):
    """全站请求体上限是 1 MB；导入接口放宽到配置的上限，所以 1 MB 多的文件能正常上传。

    超限的 413 是框架直接回的纯文本，不走统一错误格式（反向代理拦下时也是这样），前端只看状态码。
    """
    make_user(db, "zhang")
    headers = bearer(login(client, "zhang", "password123"))
    oversized = client.post("/api/v1/auth/login", json={"username": "zhang", "password": "x" * (1200 * 1024)})
    assert oversized.status_code == 413

    big_photo = b"\xff\xd8\xff\xe0" + bytes(range(256)) * 5000  # 约 1.28 MB
    assert len(big_photo) > get_settings().request_max_bytes < get_settings().import_max_total_bytes
    accepted = upload(client, headers, [("big.jpg", big_photo)])
    assert accepted.status_code == 202 and accepted.json()["total_count"] == 1
