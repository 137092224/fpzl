"""文件存储。业务代码只认这里的接口；现在存在服务器本地磁盘，以后换对象存储只改这一个文件。

目录都在 storage_root 下：
  staging/<任务号>/manifest.json      导入任务的清单：每个文件的原始文件名、暂存名、哈希、大小、类型
  staging/<任务号>/<暂存名>            上传后、处理完之前的文件。任务结束整个目录删除
  files/<用户号>/<随机名>.<扩展名>      发票原件。文件名是随机的，下载必须经过接口做权限检查（不暴露目录）
  outputs/<批次号>/<随机名>.<扩展名>    生成的三件套文件。不计入用户配额，过期可清理
"""

import hashlib
import json
import os
import shutil
import time
import uuid
from pathlib import Path

CHUNK = 1 << 20
MANIFEST = "manifest.json"


class StorageError(Exception):
    """文件读写失败。"""


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- 暂存区

    def staging_dir(self, task_id: int) -> Path:
        path = self.root / "staging" / str(task_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def stage(self, task_id: int, index: int, source, extension: str, limit: int) -> dict:
        """把一个上传的文件写进暂存区，边写边算哈希。超过 limit 字节抛 ValueError。
        source 是有 read() 的文件对象。"""
        stored = f"{index:04d}{extension}"
        target = self.staging_dir(task_id) / stored
        digest, size = hashlib.sha256(), 0
        try:
            with target.open("wb") as out:
                while chunk := source.read(CHUNK):
                    size += len(chunk)
                    if size > limit:
                        raise ValueError(f"文件超过 {human_size(limit)} 的大小上限")
                    digest.update(chunk)
                    out.write(chunk)
        except OSError as exc:
            self.discard(target)
            raise StorageError("保存上传文件失败") from exc
        except ValueError:
            self.discard(target)
            raise
        return {"stored": stored, "sha256": digest.hexdigest(), "size": size}

    def write_manifest(self, task_id: int, entries: list[dict]) -> None:
        target = self.staging_dir(task_id) / MANIFEST
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, target)

    def read_manifest(self, task_id: int) -> list[dict]:
        return json.loads((self.staging_dir(task_id) / MANIFEST).read_text(encoding="utf-8"))

    def staged_path(self, task_id: int, stored: str) -> Path:
        return self.staging_dir(task_id) / stored

    def discard(self, path: Path) -> None:
        """删掉一个不要了的暂存文件（重复的、被拒绝的）。文件已经不在也不算错。"""
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            raise StorageError("删除临时文件失败") from exc

    def remove_staging(self, task_id: int) -> None:
        shutil.rmtree(self.root / "staging" / str(task_id), ignore_errors=True)

    # ---------------------------------------------------------------- 正式文件

    def place(self, task_id: int, stored: str, user_id: int, kind: str) -> str:
        """把暂存文件复制到正式位置。返回相对 storage_root 的路径（入库用）。

        是复制不是移动：暂存文件要等数据库提交成功之后才由调用方删掉。
        中途出错（数据库断了、磁盘满了）时数据库会回滚，暂存文件必须还在，重试才能接着处理；
        复制出来的那个文件由调用方删掉，不会留下没人引用的孤儿。
        """
        folder = self.root / "files" / f"u{user_id}"
        folder.mkdir(parents=True, exist_ok=True)
        relative = f"u{user_id}/{uuid.uuid4().hex}.{_extension(kind)}"
        target = self.root / "files" / relative
        try:
            shutil.copyfile(self.staged_path(task_id, stored), target)
        except OSError as exc:
            raise StorageError("保存发票文件失败") from exc
        return relative

    def resolve(self, relative: str) -> Path:
        """相对路径转成绝对路径，并确认它还在存储目录里（防路径穿越）。"""
        root = self.root.resolve()
        path = (root / "files" / relative).resolve()
        if not path.is_relative_to(root / "files"):
            raise StorageError("非法的文件路径")
        return path

    def delete(self, relative: str) -> None:
        try:
            self.resolve(relative).unlink(missing_ok=True)
        except OSError as exc:
            raise StorageError("删除发票文件失败") from exc

    # ---------------------------------------------------------------- 输出文件

    def save_output(self, batch_id: int, extension: str, data: bytes) -> tuple[str, str]:
        """保存一个生成的三件套文件。返回（相对 storage_root 的路径, SHA-256）。

        输出不计入用户配额。先写临时名再改名，中途崩了不会留半个文件被当成成品。
        """
        folder = self.root / "outputs" / str(batch_id)
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{uuid.uuid4().hex}.{extension.lstrip('.')}"
        target = folder / name
        temp = folder / f".{name}.tmp"
        try:
            temp.write_bytes(data)
            os.replace(temp, target)
        except OSError as exc:
            self.discard(temp)
            raise StorageError("保存输出文件失败") from exc
        return f"outputs/{batch_id}/{name}", hashlib.sha256(data).hexdigest()

    def write_output(self, data: bytes, user_id: int, extension: str) -> str:
        """把生成好的输出文件写到 outputs/<用户号>/ 下。返回相对 outputs 目录的路径。"""
        folder = self.root / "outputs" / f"u{user_id}"
        folder.mkdir(parents=True, exist_ok=True)
        relative = f"u{user_id}/{uuid.uuid4().hex}.{extension.lstrip('.')}"
        target = self.root / "outputs" / relative
        try:
            target.write_bytes(data)
        except OSError as exc:
            self.discard(target)
            raise StorageError("保存输出文件失败") from exc
        return relative

    def resolve_output(self, relative: str) -> Path:
        """输出文件的相对路径转绝对路径，并确认它还在 outputs 目录里（防路径穿越）。

        两种相对写法都认：save_output 返回的 outputs/<批次>/<名>，
        和 write_output 返回的 u<用户>/<名>。"""
        root = self.root.resolve()
        base = root if relative.startswith("outputs/") else root / "outputs"
        path = (base / relative).resolve()
        if not path.is_relative_to(root / "outputs"):
            raise StorageError("非法的输出文件路径")
        return path

    def read_output(self, relative: str) -> bytes:
        try:
            return self.resolve_output(relative).read_bytes()
        except OSError as exc:
            raise StorageError("读取输出文件失败") from exc

    def delete_output(self, relative: str) -> None:
        try:
            self.resolve_output(relative).unlink(missing_ok=True)
        except OSError as exc:
            raise StorageError("删除输出文件失败") from exc

    def cleanup_outputs(self, older_than_seconds: float) -> int:
        """删掉超过时限的输出文件（默认由 worker 每天清 24 小时前的），返回删掉的个数。"""
        folder = self.root / "outputs"
        if not folder.is_dir():
            return 0
        deadline = time.time() - older_than_seconds
        removed = 0
        for path in folder.rglob("*"):
            if path.is_file() and path.stat().st_mtime < deadline:
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    continue  # 删不掉的下次再试，不因为一个文件卡住整个清理
        return removed


def _extension(kind: str) -> str:
    return {"pdf": "pdf", "xml": "xml", "ofd": "ofd", "image": "bin"}.get(kind, "bin")


def human_size(size: int) -> str:
    """给人看的大小：“12 字节”、“320 KB”、“20 MB”、“1.5 MB”、“3.4 GB”。"""
    if size < 1024:
        return f"{size} 字节"
    mb = size / (1 << 20)
    if mb < 1:
        return f"{size / 1024:.0f} KB"
    value, unit = (mb, "MB") if mb < 1024 else (mb / 1024, "GB")
    return f"{value:.1f}".rstrip("0").rstrip(".") + f" {unit}"
