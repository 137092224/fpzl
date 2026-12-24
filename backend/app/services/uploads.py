"""上传入口：校验每个文件，放进暂存区，建导入任务。真正的解析在 worker 里做（services/importer）。

- 扩展名和文件头都要对（PDF、XML、OFD、图片、ZIP）。
- ZIP 展开成里面的文件：不收嵌套压缩包，限制文件数和展开后的大小，只用文件名不用包里的路径。
- 不合格的文件不整个拒绝，而是逐个记成一条结果（parse_failed 加原因），和后续的处理结果放在一起给用户看。
"""

import logging
import zipfile
import zlib
from datetime import UTC, datetime
from pathlib import PurePosixPath

from sqlalchemy.orm import Session

from app.audit import audit
from app.core.config import get_settings
from app.core.errors import AppError
from app.models import ImportItem, ImportTask, User
from app.parsing.common import detect_kind_file, kind_for_extension
from app.storage.local import LocalStorage, human_size

log = logging.getLogger(__name__)

ARCHIVE_EXTENSIONS = (".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz")
# 文件头识别出的类型，要落在扩展名对应的这一组里才算相符
MATCHING = {"pdf": {"pdf"}, "xml": {"xml", "xml-other"}, "ofd": {"ofd"}, "image": {"image"}, "zip": {"zip"}}
MAX_NAME = 255
UNREADABLE_MEMBER = "压缩包里的这个文件读不出来（可能加了密码或已损坏）"


class _MemberSource:
    """压缩包里的一个条目，包一层再交给暂存区。读不出来（数据损坏、登记的大小和实际不符）时抛 ValueError，
    上传入口按“这个文件不合格”记一条结果，不影响同批的其他文件。"""

    def __init__(self, source) -> None:
        self._source = source

    def read(self, size: int = -1) -> bytes:
        try:
            return self._source.read(size)
        except (RuntimeError, NotImplementedError, EOFError, zipfile.BadZipFile, zlib.error) as exc:
            raise ValueError(UNREADABLE_MEMBER) from exc


def ingest(db: Session, user: User, storage: LocalStorage, uploads: list, ip: str | None = None) -> ImportTask:
    settings = get_settings()
    if not uploads:
        raise AppError("VALIDATION_FAILED", "没有收到文件", 400)
    task = ImportTask(user_id=user.id, status="queued", total_count=0, done_count=0)
    db.add(task)
    db.flush()
    audit(db, user.id, "import.create", "import_task", task.id, {"uploads": len(uploads)}, ip)
    entries: list[dict] = []
    rejected: list[tuple[str, str]] = []
    total = 0

    def reject(name: str, reason: str) -> None:
        rejected.append((name[:MAX_NAME], reason))

    def take(name: str, source, reason: str | None) -> None:
        nonlocal total
        if len(entries) + len(rejected) >= settings.import_max_files:
            raise AppError("PAYLOAD_TOO_LARGE", f"一次最多导入 {settings.import_max_files} 个文件，请分批上传", 413)
        if reason:
            reject(name, reason)
            return
        kind = kind_for_extension(name)
        if kind is None:
            reject(name, "不支持的文件类型，只能上传 PDF、XML、OFD、图片或 ZIP 压缩包")
            return
        over_limit = f"本次上传的文件总大小超过 {human_size(settings.import_max_total_bytes)}，请分批上传"
        if total >= settings.import_max_total_bytes:  # 额度已经用完：后面的文件不必再落盘
            reject(name, over_limit)
            return
        try:
            staged = storage.stage(task.id, len(entries) + 1, source, _extension(name), settings.upload_max_bytes)
        except ValueError as exc:
            reject(name, str(exc))
            return
        staged_path = storage.staged_path(task.id, staged["stored"])
        if total + staged["size"] > settings.import_max_total_bytes:  # 只拒这一个，不连累后面放得下的
            storage.discard(staged_path)
            reject(name, over_limit)
            return
        if detect_kind_file(staged_path) not in MATCHING[kind]:  # 文件头和扩展名对不上
            storage.discard(staged_path)
            reject(name, "文件内容和扩展名不符")
            return
        total += staged["size"]  # 只有收下的文件才计入本次的总额
        entries.append(
            {
                "name": name[:MAX_NAME],
                "stored": staged["stored"],
                "sha256": staged["sha256"],
                "size": staged["size"],
                "kind": kind,
            }
        )

    try:
        for upload in uploads:
            for name, source, reason in _expand(upload):
                take(name, source, reason)
        if not entries and not rejected:
            raise AppError("VALIDATION_FAILED", "压缩包里没有文件", 400)
        for name, reason in rejected:
            db.add(ImportItem(task_id=task.id, file_name=name, result="parse_failed", message=reason))
        task.done_count = len(rejected)
        task.total_count = len(entries) + len(rejected)
        if entries:
            storage.write_manifest(task.id, entries)
        else:
            task.status, task.finished_at = "done", datetime.now(UTC)
        db.commit()
    except Exception:
        db.rollback()
        storage.remove_staging(task.id)
        raise
    if not entries:
        storage.remove_staging(task.id)
    return task


def _expand(upload):
    """普通文件原样交出；ZIP 展开成里面的文件。每项是（文件名, 文件对象或 None, 拒绝原因或 None）。"""
    settings = get_settings()
    name = _safe_name(upload.filename or "")
    head = upload.file.read(4)
    upload.file.seek(0)
    if head[:2] == b"PK" and name.lower().endswith(".zip"):
        try:
            with zipfile.ZipFile(upload.file) as archive:
                members = [info for info in archive.infolist() if not info.is_dir()]
                if len(members) > settings.import_max_files:
                    raise AppError(
                        "PAYLOAD_TOO_LARGE", f"压缩包里的文件超过 {settings.import_max_files} 个，请分批上传", 413
                    )
                if sum(info.file_size for info in members) > settings.zip_max_uncompressed_bytes:
                    raise AppError(
                        "PAYLOAD_TOO_LARGE",
                        f"压缩包展开后超过 {human_size(settings.zip_max_uncompressed_bytes)}，请分批上传",
                        413,
                    )
                for info in members:  # 只用文件名，不用包里的路径，带路径穿越的条目也写不到别处去
                    member_name = _safe_name(PurePosixPath(info.filename.replace("\\", "/")).name)
                    if not member_name:
                        continue
                    if member_name.lower().endswith(ARCHIVE_EXTENSIONS):
                        yield member_name, None, "压缩包里不能再套压缩包，请先解压"
                        continue
                    try:
                        source = archive.open(info)
                    except (RuntimeError, NotImplementedError, OSError, zipfile.BadZipFile):
                        yield member_name, None, UNREADABLE_MEMBER
                        continue
                    try:
                        yield member_name, _MemberSource(source), None
                    finally:
                        source.close()  # 这个文件被读完或者被拒掉不用读，都关掉再轮到下一个
        except zipfile.BadZipFile as exc:
            raise AppError("VALIDATION_FAILED", "ZIP 压缩包打不开，可能已损坏", 400) from exc
        return
    if name.lower().endswith(ARCHIVE_EXTENSIONS):
        yield name, None, "请上传 ZIP 格式的压缩包，其他压缩格式请先解压"
        return
    yield name, upload.file, None


def _safe_name(name: str) -> str:
    """去掉路径部分和控制字符，限长。"""
    name = PurePosixPath(name.replace("\\", "/")).name
    cleaned = "".join(ch for ch in name if ch.isprintable() and ch not in '<>:"|?*').strip(" .")
    return cleaned[:MAX_NAME] or "未命名文件"


def _extension(name: str) -> str:
    dot = name.rfind(".")
    return name[dot : dot + 8].lower() if dot >= 0 else ""
