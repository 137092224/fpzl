"""解析共用的工具：文字归一化、税号、日期、文件类型识别。"""

import io
import re
import unicodedata
import zipfile
from datetime import date

# 统一社会信用代码（GB 32100-2015）：31 个字符、17 位权重，第 18 位是校验位
USCC_CHARS = "0123456789ABCDEFGHJKLMNPQRTUWXY"
USCC_WEIGHTS = [1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28]

# 不带标签的税号：15~20 位大写字母数字，前后不能再挨着同类字符
TAX_ID = re.compile(r"(?<![A-Z0-9])[A-Z0-9]{15,20}(?![A-Z0-9])")
# 紧跟在标签后面的税号。多留几位，因为后面可能粘着密码区的数字
_LABELED_TAX_ID = re.compile(r"(?:统一社会信用代码|纳税人识别号)\s*[:：/]?\s*([A-Z0-9]{15,24})")
# 连续的大写字母数字串，最长 40 位
_ALNUM_RUN = re.compile(r"[A-Z0-9]{15,40}")

_DATE_PATTERNS = (
    re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"),
    re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})"),
)

# 文件类型：扩展名和文件头要对应得上
EXTENSIONS = {
    "pdf": {".pdf"},
    "xml": {".xml"},
    "ofd": {".ofd"},
    "image": {".jpg", ".jpeg", ".png", ".webp", ".bmp"},
    "zip": {".zip"},
}
# 按文件头判断类型时读开头这么多字节就够（ZIP 除外：要看包里的目录）
HEAD_BYTES = 4096


def norm(text: str) -> str:
    """NFKC 归一化。有的票把“子”嵌成康熙部首，全角冒号、全角空格也会变成半角。"""
    return unicodedata.normalize("NFKC", text)


def uscc_valid(code: str) -> bool:
    if len(code) != 18 or any(c not in USCC_CHARS for c in code):
        return False
    return code[17] == uscc_check_digit(code[:17])


def uscc_check_digit(first_17: str) -> str:
    total = sum(USCC_CHARS.index(c) * w for c, w in zip(first_17, USCC_WEIGHTS, strict=True))
    return USCC_CHARS[0 if total % 31 == 0 else 31 - total % 31]


def find_tax_id(text: str) -> str | None:
    """整块文字里找税号：先认紧跟在标签后面的，再在全文里找。"""
    for match in _LABELED_TAX_ID.finditer(text):
        found = tax_id_in(match.group(1))
        if found:
            return found
    return tax_id_in(text)


def tax_id_in(text: str) -> str | None:
    """一段文字里的税号：先找校验位正确的 18 位代码；找不到再认 15~20 位的（三证合一前的旧税号、个人的身份证号）。
    税号可能和密码区的数字粘在一起，所以先按最长 40 位的连续串取出来，再在里面找。"""
    runs = _ALNUM_RUN.findall(text)
    for run in runs:
        for start in range(len(run) - 17):
            if uscc_valid(run[start : start + 18]):
                return run[start : start + 18]
    return next((run for run in runs if 15 <= len(run) <= 20), None)


def parse_date(text: str | None) -> date | None:
    """“2026年08月30日”、“2026-08-30”、“2026-08-30 12:00:00”。"""
    if not text:
        return None
    text = norm(text)
    for pattern in _DATE_PATTERNS:
        match = pattern.search(text)
        if match:
            try:
                return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            except ValueError:
                return None
    return None


def kind_for_extension(filename: str) -> str | None:
    """扩展名对应的类型。不认识的扩展名返回 None。"""
    dot = filename.rfind(".")
    if dot < 0:
        return None
    wanted = filename[dot:].lower()
    return next((kind for kind, extensions in EXTENSIONS.items() if wanted in extensions), None)


def image_type(data: bytes) -> tuple[str, str] | None:
    """图片的具体类型，返回（MIME 类型, 扩展名）；不是认识的图片返回 None。
    下载原件时用它给出正确的类型，浏览器才能直接显示。只看开头的字节。"""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", "png"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    if data.startswith(b"BM"):
        return "image/bmp", "bmp"
    return None


def detect_kind(data: bytes) -> str:
    """按文件头判断类型：pdf、xml、ofd、image、zip，判断不出是 unknown。"""
    if data.startswith(b"%PDF-"):
        return "pdf"
    if image_type(data):
        return "image"
    if data.startswith(b"PK\x03\x04"):
        return "ofd" if _is_ofd(data) else "zip"
    stripped = data.lstrip(b"\xef\xbb\xbf \t\r\n")
    if stripped.startswith(b"<"):
        if _xml_root(stripped) == "EInvoice":
            return "xml"
        return "xml-other"
    return "unknown"


def detect_kind_file(path) -> str:
    """按文件头判断类型，只读文件开头，不把整个文件读进内存。

    上传时已经写进磁盘的文件走这里：单个文件最大 20 MB，整份读进来只为看头几个字节不划算。
    ZIP 类的要翻包里的目录，那时才打开整个包（按路径读，不进内存）。
    """
    with open(path, "rb") as handle:
        head = handle.read(HEAD_BYTES)
    if head.startswith(b"PK\x03\x04"):
        return "ofd" if _is_ofd_path(path) else "zip"
    return detect_kind(head)


def _has_ofd_root(archive: zipfile.ZipFile) -> bool:
    return any(name.rstrip("/").lower() == "ofd.xml" for name in archive.namelist())


def _is_ofd(data: bytes) -> bool:
    """OFD 是 zip 包，根目录下有 OFD.xml。包坏了或不是 OFD 都返回 False。"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return _has_ofd_root(archive)
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError, EOFError):
        return False


def _is_ofd_path(path) -> bool:
    try:
        with zipfile.ZipFile(path) as archive:
            return _has_ofd_root(archive)
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError, EOFError):
        return False


def _xml_root(data: bytes) -> str:
    """根节点的名字（去掉命名空间）。跳过 XML 声明、注释和文档类型声明。"""
    match = re.search(rb"<([A-Za-z_][\w.\-:]*)", re.sub(rb"^<\?.*?\?>|<!--.*?-->", b"", data[:4096], flags=re.S))
    if match is None:
        return ""
    return match.group(1).decode("ascii", "replace").rsplit(":", 1)[-1]
