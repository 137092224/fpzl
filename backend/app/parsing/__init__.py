"""票据解析入口：按文件类型路由。

解析只负责读出票面写了什么；这张票能不能报销，由 services/invoice_checks 判断。
"""

from pathlib import Path

from app.parsing.common import detect_kind, detect_kind_file
from app.parsing.errors import NotAnInvoice, ParseError, UnreadableInvoice
from app.parsing.pdf_text import parse_pdf
from app.parsing.types import ParsedInvoice, ParsedItem
from app.parsing.xml_einvoice import parse_xml

# 读不出票面的文件，进池时记的版面类型（R17：不猜字段，转待复核）
MANUAL_REASONS = {
    "image": "照片要先识别才能读出票面，识别功能还没上线，请手工填写",
    "ofd": "暂不支持自动识别 OFD 文件。请上传这张票的 PDF 或 XML，或者手工填写",
    "unknown": "读不出票面内容，请手工填写",
}


def parse_invoice(source: bytes | Path) -> ParsedInvoice:
    """把一个文件读成一张发票。读不出时抛 ParseError 的子类，调用方据此决定转待复核还是拒绝。

    source 是文件内容（测试、命令行用），或者磁盘上的路径（导入流水线用，按路径读，不整份进内存）。
    """
    kind = detect_kind(source) if isinstance(source, bytes) else detect_kind_file(source)
    if kind == "pdf":
        return parse_pdf(source)
    if kind == "xml":
        return parse_xml(source)
    if kind in ("image", "ofd"):
        raise UnreadableInvoice(kind, MANUAL_REASONS[kind])
    if kind in ("unknown", "xml-other"):  # 认不出内容的文件也进池人工填，宁可多一条待复核，也不直接丢掉
        raise UnreadableInvoice("unknown", MANUAL_REASONS["unknown"])
    raise NotAnInvoice(kind)


def manual_reason(kind: str) -> str:
    """按文件类型给出“为什么要人工填写”的说明。"""
    return MANUAL_REASONS.get(kind, MANUAL_REASONS["unknown"])


__all__ = [
    "NotAnInvoice",
    "ParseError",
    "ParsedInvoice",
    "ParsedItem",
    "UnreadableInvoice",
    "detect_kind",
    "detect_kind_file",
    "manual_reason",
    "parse_invoice",
]
