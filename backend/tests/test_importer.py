"""导入流水线：上传入口 + worker 处理。票据都是合成的假票。"""

import hashlib
import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from starlette.datastructures import UploadFile

from app.core.config import get_settings
from app.core.errors import AppError
from app.models import AuditLog, ImportItem, ImportTask, Invoice
from app.services import importer, rules
from app.services.uploads import ingest
from app.storage.local import StorageError, human_size
from app.worker import loop as worker
from tests.conftest import make_user, run_worker
from tests.factories import (
    BUYER,
    BUYER_ID,
    NUMBER,
    SELLER_ID,
    einvoice_xml,
    esh_pdf,
    make_pdf,
    photo,
    with_corrupt_member,
    with_falsified_size,
    zip_of,
)

OTHER_NUMBER = "26987654321012345678"
THIRD_NUMBER = "26111111111111111111"


def ingest_files(db, user, storage, files) -> ImportTask:
    uploads = [UploadFile(file=io.BytesIO(data), filename=name) for name, data in files]
    return ingest(db, user, storage, uploads)


def results(db, task_id) -> list[tuple]:
    items = db.scalars(select(ImportItem).where(ImportItem.task_id == task_id).order_by(ImportItem.id))
    return [(i.file_name, i.result, i.invoice_id, i.message) for i in items]


def stored_files(storage) -> list[str]:
    folder = storage.root / "files"
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file())


def invoice_count(db) -> int:
    return db.scalar(select(func.count()).select_from(Invoice))


def test_pdf_is_imported_and_stored(db, storage):
    user = make_user(db, "zhang", name="张三")
    rules.seed(db, user.id)
    data = esh_pdf()
    task = ingest_files(db, user, storage, [("a.pdf", data)])
    assert (task.status, task.total_count, task.done_count, task.attempts) == ("queued", 1, 0, 0)

    assert run_worker(db, storage) == [task.id]

    db.refresh(task)
    assert (task.status, task.done_count, task.attempts, task.finished_at is not None) == ("done", 1, 1, True)
    [(name, result, invoice_id, message)] = results(db, task.id)
    invoice = db.get(Invoice, invoice_id)
    assert (name, result) == ("a.pdf", "ok")
    assert (invoice.status, invoice.buyer_kind, invoice.parse_method) == ("available", "unknown", "direct")
    assert (invoice.category, invoice.category_source) == ("交通", "tax_class")
    assert "分类：交通" in message
    assert (invoice.total_cents, invoice.invoice_number, invoice.fingerprint) == (2731, NUMBER, f"ELEC:{NUMBER}")
    assert invoice.extra["review_problems"] == []
    assert [(i.line_no, i.name, i.tax_category, i.total_cents) for i in invoice.items] == [
        (1, "客运服务费", "运输服务", 2731),
    ]
    [file_row] = invoice.files
    assert file_row.kind == "pdf"
    assert file_row.file_sha256 == hashlib.sha256(data).hexdigest()
    assert storage.resolve(file_row.file_path).is_file()
    assert (file_row.page_width_mm, file_row.page_height_mm, file_row.page_count) == (
        Decimal("210.0"),
        Decimal("140.0"),
        1,
    )
    db.refresh(user)
    assert user.storage_used_bytes == len(data)
    assert not (storage.root / "staging" / str(task.id)).exists()  # 处理完，暂存目录删掉
    actions = [a.action for a in db.scalars(select(AuditLog).order_by(AuditLog.id))]
    assert actions == ["import.create", "invoice.import"]


def test_same_file_twice_in_one_task(db, storage):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    data = esh_pdf()
    task = ingest_files(db, user, storage, [("a.pdf", data), ("copy.pdf", data)])
    run_worker(db, storage)
    assert [(r[0], r[1]) for r in results(db, task.id)] == [("a.pdf", "ok"), ("copy.pdf", "duplicate_file")]
    assert invoice_count(db) == 1


def test_same_file_uploaded_again_is_rejected(db, storage):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    ingest_files(db, user, storage, [("a.pdf", esh_pdf())])
    run_worker(db, storage)
    task = ingest_files(db, user, storage, [("a.pdf", esh_pdf())])
    run_worker(db, storage)
    [(name, result, invoice_id, _)] = results(db, task.id)
    assert (result, invoice_id) == ("duplicate_file", None)
    assert invoice_count(db) == 1
    assert len(stored_files(storage)) == 1


def test_same_invoice_in_another_file_is_duplicate_for_the_owner(db, storage):
    user = make_user(db, "zhang", name="张三")
    rules.seed(db, user.id)
    ingest_files(db, user, storage, [("a.pdf", esh_pdf())])
    run_worker(db, storage)
    task = ingest_files(db, user, storage, [("a-again.pdf", esh_pdf(remark="第二次下载"))])
    run_worker(db, storage)
    [(name, result, invoice_id, message)] = results(db, task.id)
    assert (result, invoice_id) == ("duplicate_invoice", None)
    assert "你已经导入过" in message and "可用" in message
    assert invoice_count(db) == 1
    assert len(stored_files(storage)) == 1


def test_same_invoice_from_another_person_does_not_reveal_who(db, storage):
    first = make_user(db, "zhang", name="张三")
    rules.seed(db, first.id)
    ingest_files(db, first, storage, [("a.pdf", esh_pdf())])
    run_worker(db, storage)
    li = make_user(db, "li", name="李四")
    task = ingest_files(db, li, storage, [("b.pdf", esh_pdf(remark="李四自己下载的一份"))])  # 文件不同，票相同
    run_worker(db, storage)
    [(name, result, _, message)] = results(db, task.id)
    assert (result, name) == ("duplicate_invoice", "b.pdf")
    assert "被人导入" in message
    assert "张三" not in message


def test_pdf_and_xml_of_one_invoice_merge_into_one_record(db, storage):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    pdf, xml = esh_pdf(), einvoice_xml()
    task = ingest_files(db, user, storage, [("a.pdf", pdf), ("a.xml", xml)])
    run_worker(db, storage)
    found = results(db, task.id)
    assert [(r[0], r[1]) for r in found] == [("a.xml", "ok"), ("a.pdf", "ok")]
    assert found[0][2] == found[1][2] and "合并" in found[1][3]
    invoice = db.get(Invoice, found[0][2])
    assert invoice_count(db) == 1
    # 票面字段取自结构化的 XML（R19）
    assert (invoice.layout_type, invoice.total_cents, invoice.category) == ("esh_xml", 46420, "餐饮")
    assert sorted(f.kind for f in invoice.files) == ["pdf", "xml"]
    pdf_row = next(f for f in invoice.files if f.kind == "pdf")
    xml_row = next(f for f in invoice.files if f.kind == "xml")
    assert (pdf_row.page_count, pdf_row.page_width_mm) == (1, Decimal("210.0"))
    assert (xml_row.page_count, xml_row.page_width_mm) == (None, None)
    db.refresh(user)
    assert user.storage_used_bytes == len(pdf) + len(xml)
    assert len(stored_files(storage)) == 2


def test_photo_waits_for_manual_entry(db, storage):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    data = photo()
    task = ingest_files(db, user, storage, [("c.jpg", data)])
    run_worker(db, storage)
    [(name, result, invoice_id, message)] = results(db, task.id)
    assert (name, result) == ("c.jpg", "review")
    assert "手工填写" in message
    invoice = db.get(Invoice, invoice_id)
    assert (invoice.status, invoice.parse_method, invoice.layout_type) == ("pending_review", "manual", "image")
    assert (invoice.total_cents, invoice.seller_name, invoice.category, invoice.issue_date) == (None, None, None, None)
    assert invoice.extra["needs_manual_entry"] is True
    assert invoice.fingerprint == "IMG:" + hashlib.sha256(data).hexdigest()
    assert [f.kind for f in invoice.files] == ["image"]
    assert len(stored_files(storage)) == 1


def test_pdf_without_text_layer_waits_for_manual_entry(db, storage):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    task = ingest_files(db, user, storage, [("scan.pdf", make_pdf([]))])
    run_worker(db, storage)
    [(name, result, invoice_id, _)] = results(db, task.id)
    assert (result, db.get(Invoice, invoice_id).layout_type) == ("review", "image")


def test_red_invoice_is_not_stored(db, storage):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    task = ingest_files(db, user, storage, [("red.xml", einvoice_xml(red=True))])
    run_worker(db, storage)
    [(name, result, invoice_id, message)] = results(db, task.id)
    assert (result, invoice_id) == ("red_invoice", None)
    assert "红字发票不入池" in message
    assert invoice_count(db) == 0
    assert stored_files(storage) == []
    db.refresh(user)
    assert user.storage_used_bytes == 0


def test_quota_exceeded(db, storage):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    user.storage_quota_bytes = 10
    db.commit()
    task = ingest_files(db, user, storage, [("a.pdf", esh_pdf())])
    run_worker(db, storage)
    [(name, result, invoice_id, message)] = results(db, task.id)
    assert (result, invoice_id) == ("quota_exceeded", None)
    assert "存储空间不够，还差 5 KB" in message  # 提示还差多少
    assert invoice_count(db) == 0
    assert stored_files(storage) == []
    assert not (storage.root / "staging" / str(task.id)).exists()


def test_buyer_title_decides_whether_the_invoice_is_held(db, storage):
    user = make_user(db, "zhang", name="张三")
    rules.seed(db, user.id)
    rules.set_rule(db, "company.info", {"name": BUYER, "tax_no": BUYER_ID, "legacy_tax_nos": []}, actor_id=user.id)
    task = ingest_files(
        db,
        user,
        storage,
        [
            ("company.pdf", esh_pdf()),
            ("self.pdf", esh_pdf(number=OTHER_NUMBER, buyer="张三", buyer_id="")),
            ("other.pdf", esh_pdf(number=THIRD_NUMBER, buyer="别家公司", buyer_id=SELLER_ID)),
        ],
    )
    run_worker(db, storage)
    found = {r[0]: r for r in results(db, task.id)}
    assert found["company.pdf"][1] == "ok"
    assert found["self.pdf"][1] == "ok"
    assert found["other.pdf"][1] == "held_title"
    by_file = {name: db.get(Invoice, row[2]) for name, row in found.items()}
    assert (by_file["company.pdf"].buyer_kind, by_file["company.pdf"].status) == ("company", "available")
    assert (by_file["self.pdf"].buyer_kind, by_file["self.pdf"].status) == ("self", "available")
    assert (by_file["other.pdf"].buyer_kind, by_file["other.pdf"].status) == ("other", "held")
    assert "财务" in found["other.pdf"][3]


def test_failed_checks_send_the_invoice_to_review(db, storage):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    task = ingest_files(db, user, storage, [("bad.pdf", esh_pdf(total="99.99"))])
    run_worker(db, storage)
    [(name, result, invoice_id, message)] = results(db, task.id)
    invoice = db.get(Invoice, invoice_id)
    assert (result, invoice.status) == ("review", "pending_review")
    assert "需要复核" in message and "价税合计" in message
    assert invoice.total_cents == 2731  # 库里按“金额 + 税额”存，票面印的另一个值留在 extra 里
    assert invoice.extra["printed_total_cents"] == 9999
    assert invoice.extra["review_problems"]


def test_zip_is_expanded(db, storage):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    archive = zip_of(
        {
            "发票/d1.pdf": esh_pdf(),
            "../../evil.pdf": esh_pdf(number=OTHER_NUMBER),
            "发票/嵌套.zip": zip_of({"x.pdf": esh_pdf()}),
            "说明.txt": "说明".encode(),
        }
    )
    task = ingest_files(db, user, storage, [("all.zip", archive)])
    assert (task.total_count, task.done_count) == (4, 2)  # 当场拒绝的两个先记上
    rejected = {r[0]: r for r in results(db, task.id)}
    assert (rejected["嵌套.zip"][1], rejected["说明.txt"][1]) == ("parse_failed", "parse_failed")
    assert "不能再套压缩包" in rejected["嵌套.zip"][3]
    run_worker(db, storage)
    found = sorted((r[0], r[1]) for r in results(db, task.id))
    expected = [("d1.pdf", "ok"), ("evil.pdf", "ok"), ("嵌套.zip", "parse_failed"), ("说明.txt", "parse_failed")]
    assert found == sorted(expected)
    assert invoice_count(db) == 2
    assert all(name.startswith("u") and ".." not in name for name in stored_files(storage))


def test_upload_validation_rejects_bad_files_one_by_one(db, storage, monkeypatch):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    monkeypatch.setattr(get_settings(), "upload_max_bytes", 2000)  # 照片 1 KB 多，能过大小检查；PDF 几 KB，过不了
    task = ingest_files(
        db,
        user,
        storage,
        [
            ("a.exe", b"MZ\x90\x00 executable"),
            ("fake.pdf", photo()),
            ("big.pdf", esh_pdf()),
        ],
    )
    found = {r[0]: r for r in results(db, task.id)}
    assert "不支持的文件类型" in found["a.exe"][3]
    assert "文件内容和扩展名不符" in found["fake.pdf"][3]
    assert "文件超过" in found["big.pdf"][3]
    assert (task.status, task.total_count, task.done_count) == ("done", 3, 3)  # 全被拒绝的任务直接结束
    assert not (storage.root / "staging").exists() or not any((storage.root / "staging").iterdir())
    assert run_worker(db, storage) == []


def test_broken_zip_rejects_the_whole_request(db, storage):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    with pytest.raises(AppError) as caught:
        ingest_files(db, user, storage, [("bad.zip", b"PK\x03\x04" + bytes(64))])
    assert caught.value.status == 400
    assert db.scalar(select(func.count()).select_from(ImportTask)) == 0  # 任务没有留下
    assert not (storage.root / "staging").exists() or not any((storage.root / "staging").iterdir())


def test_unreadable_member_in_a_zip_rejects_only_that_file(db, storage):
    """压缩包能打开，但里面有个文件的数据坏了、或者登记的大小是假的：读它的时候才报错。
    只拒这一个文件，同包的其他文件照常处理。"""
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    broken = [
        with_corrupt_member(zip_of({"坏文件.jpg": photo(), "好文件.pdf": esh_pdf(number=OTHER_NUMBER)})),
        with_falsified_size(zip_of({"坏文件.jpg": photo(), "好文件.pdf": esh_pdf(number=THIRD_NUMBER)})),
    ]
    for archive in broken:
        task = ingest_files(db, user, storage, [("all.zip", archive)])
        found = {r[0]: r for r in results(db, task.id)}
        assert found["坏文件.jpg"][1] == "parse_failed"
        assert "读不出来" in found["坏文件.jpg"][3]
        run_worker(db, storage)
        found = {r[0]: r for r in results(db, task.id)}
        assert found["好文件.pdf"][1] == "ok"
        assert (task.status, task.done_count, task.total_count) == ("done", 2, 2)


def test_expanded_size_limit_is_checked_and_the_message_follows_the_setting(db, storage, monkeypatch):
    """展开后的大小上限可以配置，提示里写的是配置的数，不是写死的值。"""
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    monkeypatch.setattr(get_settings(), "zip_max_uncompressed_bytes", 3000)
    archive = zip_of({"a.jpg": photo(), "b.jpg": photo(), "c.jpg": photo()})  # 三个 1036 字节，超过 3000
    with pytest.raises(AppError) as caught:
        ingest_files(db, user, storage, [("all.zip", archive)])
    assert (caught.value.status, caught.value.code) == (413, "PAYLOAD_TOO_LARGE")
    assert "3 KB" in caught.value.message
    assert db.scalar(select(func.count()).select_from(ImportTask)) == 0  # 任务没有留下


def test_no_files_is_rejected(db, storage):
    user = make_user(db, "zhang")
    with pytest.raises(AppError):
        ingest(db, user, storage, [])


def test_total_size_limit_rejects_only_the_file_that_does_not_fit(db, storage, monkeypatch):
    """总大小超限只拒放不下的那一个：被拒的文件不计入总额，后面放得下的小文件照常收。"""
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    big, small = esh_pdf(), photo()
    monkeypatch.setattr(get_settings(), "import_max_total_bytes", len(small) + 100)
    task = ingest_files(db, user, storage, [("big.pdf", big), ("small.jpg", small)])
    assert (task.status, task.total_count, task.done_count) == ("queued", 2, 1)

    run_worker(db, storage)
    found = {r[0]: r for r in results(db, task.id)}
    assert found["big.pdf"][1] == "parse_failed" and "总大小" in found["big.pdf"][3]
    assert found["small.jpg"][1] == "review"
    assert len(stored_files(storage)) == 1


def test_error_in_one_file_does_not_stop_the_task(db, storage, monkeypatch):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    task = ingest_files(db, user, storage, [("a.pdf", esh_pdf()), ("b.pdf", esh_pdf(number=OTHER_NUMBER))])
    real = importer._create_invoice
    calls = []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("解析库出了意料之外的错")
        return real(*args, **kwargs)

    monkeypatch.setattr(importer, "_create_invoice", flaky)
    assert run_worker(db, storage) == [task.id]
    found = results(db, task.id)
    assert [(r[0], r[1]) for r in found] == [("a.pdf", "parse_failed"), ("b.pdf", "ok")]
    assert "程序出错" in found[0][3]
    assert found[0][2] is None
    db.refresh(task)
    assert (task.status, task.done_count) == ("done", 2)
    assert invoice_count(db) == 1
    assert len(stored_files(storage)) == 1


def test_task_resumes_where_it_stopped(db, storage):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    task = ingest_files(db, user, storage, [("a.pdf", esh_pdf()), ("b.pdf", esh_pdf(number=OTHER_NUMBER))])
    # 模拟 worker 处理完第一个文件后崩溃：任务停在 running，第二个文件没处理
    assert worker.claim_next(db) == (task.id, 1)
    context = importer._context(db, task, storage)
    first = storage.read_manifest(task.id)[0]
    outcome = importer._process_entry(db, context, first)
    db.add(
        ImportItem(
            task_id=task.id,
            file_name=first["name"],
            file_sha256=first["sha256"],
            result=outcome.result,
            invoice_id=outcome.invoice_id,
        )
    )
    task.done_count = 1
    db.commit()

    # 心跳超时了才算卡住：把心跳往前拨过回收窗口
    task.heartbeat_at = datetime.now(UTC) - timedelta(seconds=get_settings().worker_stale_seconds + 60)
    db.commit()
    assert worker.recover_stuck(db) == 1
    assert run_worker(db, storage) == [task.id]
    db.refresh(task)
    assert (task.status, task.done_count, task.attempts) == ("done", 2, 2)
    assert [r[0] for r in results(db, task.id)] == ["a.pdf", "b.pdf"]
    assert invoice_count(db) == 2


def test_task_with_a_fresh_heartbeat_is_not_recovered(db, storage):
    """别的 worker 正在处理的任务（心跳是新的）不会被回收，所以同时跑多个 worker 是安全的。"""
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    task = ingest_files(db, user, storage, [("a.pdf", esh_pdf())])
    assert worker.claim_next(db) == (task.id, 1)
    assert worker.recover_stuck(db) == 0
    db.refresh(task)
    assert task.status == "running"


def test_commit_failure_leaves_no_orphan_and_keeps_the_staged_file(db, storage, monkeypatch):
    """提交失败：复制到正式目录的文件要删掉，暂存文件要留着，放回队列后重试才能接着处理。"""
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    task = ingest_files(db, user, storage, [("a.pdf", esh_pdf())])
    assert worker.claim_next(db) == (task.id, 1)

    def failing_commit():
        raise RuntimeError("数据库断了")

    monkeypatch.setattr(db, "commit", failing_commit)
    importer.process_task(db, task.id, storage)
    monkeypatch.undo()

    assert stored_files(storage) == []  # 没有留下没人引用的文件
    staged = [path.name for path in storage.staging_dir(task.id).iterdir() if path.name != "manifest.json"]
    assert staged  # 暂存文件还在
    assert invoice_count(db) == 0


def test_task_is_abandoned_after_too_many_attempts(db, storage):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    task = ingest_files(db, user, storage, [("poison.pdf", esh_pdf())])
    task.attempts = 3
    db.commit()
    assert run_worker(db, storage) == []  # 不再处理，直接标成失败
    db.refresh(task)
    assert task.status == "failed" and "停止重试" in task.error
    assert invoice_count(db) == 0
    assert not (storage.root / "staging" / str(task.id)).exists()


def test_storage_refuses_paths_outside_its_folder(storage):
    with pytest.raises(StorageError):
        storage.resolve("u1/../../../etc/passwd")


def test_human_size():
    assert human_size(12) == "12 字节"
    assert human_size(2048) == "2 KB"
    assert human_size(3 * 1024 * 1024 + 200_000) == "3.2 MB"
    assert human_size(20 * 1024 * 1024) == "20 MB"  # 整数不带“.0”
    assert human_size(5 * 1024**3) == "5 GB"
