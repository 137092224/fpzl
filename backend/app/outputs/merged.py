"""合并发票 PDF：一页两张（半页格居中缩放、中间裁剪虚线）或一页一张（原尺寸）。

只有 XML/OFD、没有 PDF 和图片的票生成占位页，写清票号、销方、金额，
打印出来和纸质票一起装订时不缺页。只有图片的票把图片嵌入。
"""

from datetime import date
from pathlib import Path

import pymupdf

MM = 72 / 25.4
# 角标和占位页用宋体 china-ss：票面 PDF 自己多半带 china-s 字体，
# 同一页再用 china-s 写字会和票面的字体资源冲突，打印出来是乱码
FONT = "china-ss"
A4_WIDTH_MM, A4_HEIGHT_MM = 210, 297
SLOT_WIDTH_MM, SLOT_HEIGHT_MM = 194, 130  # 一页两张时每张票占的半页格


def build_merged_pdf(entries: list[dict], layout: str = "2up", tags: bool = False) -> bytes:
    """entries 每项一张票：file_kind（pdf/image/None）、file_path、invoice_number、
    seller_name、category、total_cents、issue_date。按开票日期、票号排序后拼版。"""
    ordered = sorted(entries, key=_sort_key)
    sheets = []
    source_docs = []  # 已打开的源 PDF，去重后统一在 finally 关闭
    doc = None
    try:
        for seq, entry in enumerate(ordered, 1):
            new_sheets = _sheets_of(entry, seq)
            sheets.extend(new_sheets)
            # 边展开边登记：后面某张票展开/绘制抛错时，前面已打开的也不泄漏
            for sheet in new_sheets:
                source = sheet.get("doc")
                if source is not None and all(source is not seen for seen in source_docs):
                    source_docs.append(source)
        doc = pymupdf.open()
        if layout == "1up":
            for sheet in sheets:
                _draw_1up(doc, sheet, tags)
        else:
            for index in range(0, len(sheets), 2):
                page = doc.new_page(width=A4_WIDTH_MM * MM, height=A4_HEIGHT_MM * MM)
                _draw_cut_line(page)
                _draw_in_slot(page, sheets[index], _slot_rect(0), tags)
                if index + 1 < len(sheets):
                    _draw_in_slot(page, sheets[index + 1], _slot_rect(1), tags)
        # 先 tobytes 再关源文档和输出文档，顺序最稳妥
        return doc.tobytes()
    finally:
        for source in source_docs:
            _close_quietly(source)
        if doc is not None:
            _close_quietly(doc)


def _close_quietly(doc) -> None:
    """关闭文档，重复关闭/已损坏时不让关闭本身的异常盖掉原始异常。"""
    try:
        doc.close()
    except Exception:
        pass


def _sort_key(entry: dict):
    return (
        entry.get("issue_date") is None,
        entry.get("issue_date") or date.max,
        entry.get("invoice_number") or "",
        entry.get("invoice_id") or 0,
    )


def _sheets_of(entry: dict, seq: int) -> list[dict]:
    """一张票展开成要拼的页：PDF 有几页就几页，图片和占位各一页。"""
    kind, path = entry.get("file_kind"), entry.get("file_path")
    if kind == "pdf" and path:
        try:
            source = pymupdf.open(path)
        except Exception:
            return [{**entry, "seq": seq, "kind": "placeholder", "note": "PDF 文件无法读取"}]
        try:
            page_count = len(source)
        except Exception:
            _close_quietly(source)  # 打开了但读不了：关掉再占位，不泄漏句柄
            return [{**entry, "seq": seq, "kind": "placeholder", "note": "PDF 文件无法读取"}]
        if page_count == 0:
            # 损坏文件被修复成 0 页等情况：占位说明，别让这张票悄悄消失
            _close_quietly(source)
            return [{**entry, "seq": seq, "kind": "placeholder", "note": "PDF 文件无法读取"}]
        return [
            {**entry, "seq": seq, "kind": "pdf", "doc": source, "page_no": page_no} for page_no in range(page_count)
        ]
    if kind == "image" and path:
        return [{**entry, "seq": seq, "kind": "image", "path": Path(path)}]
    return [{**entry, "seq": seq, "kind": "placeholder", "note": "无可打印文件（仅 XML/OFD）"}]


def _slot_rect(slot: int) -> pymupdf.Rect:
    x = (A4_WIDTH_MM - SLOT_WIDTH_MM) / 2
    half = A4_HEIGHT_MM / 2
    y = slot * half + (half - SLOT_HEIGHT_MM) / 2
    return pymupdf.Rect(x * MM, y * MM, (x + SLOT_WIDTH_MM) * MM, (y + SLOT_HEIGHT_MM) * MM)


def _draw_cut_line(page) -> None:
    y = A4_HEIGHT_MM / 2 * MM
    shape = page.new_shape()
    shape.draw_line(pymupdf.Point(0, y), pymupdf.Point(A4_WIDTH_MM * MM, y))
    shape.finish(color=(0.5, 0.5, 0.5), width=0.5, dashes="[4 4] 0")
    shape.commit()


def _fit_rect(source_width: float, source_height: float, slot: pymupdf.Rect) -> pymupdf.Rect:
    """把源页面等比缩放进格子并居中，返回目标矩形（pt）。"""
    scale = min(slot.width / source_width, slot.height / source_height)
    width, height = source_width * scale, source_height * scale
    x = slot.x0 + (slot.width - width) / 2
    y = slot.y0 + (slot.height - height) / 2
    return pymupdf.Rect(x, y, x + width, y + height)


def _draw_in_slot(page, sheet: dict, slot: pymupdf.Rect, tags: bool) -> None:
    if sheet["kind"] == "pdf":
        source_page = sheet["doc"][sheet["page_no"]]
        target = _fit_rect(source_page.rect.width, source_page.rect.height, slot)
        page.show_pdf_page(target, sheet["doc"], sheet["page_no"])
    elif sheet["kind"] == "image":
        _draw_image(page, sheet, slot)
    else:
        _draw_placeholder(page, sheet, slot)
    if tags:
        _draw_tag(page, sheet, slot)


def _draw_1up(doc, sheet: dict, tags: bool) -> None:
    if sheet["kind"] == "pdf":
        source_page = sheet["doc"][sheet["page_no"]]
        page = doc.new_page(width=source_page.rect.width, height=source_page.rect.height)
        page.show_pdf_page(page.rect, sheet["doc"], sheet["page_no"])
        slot = page.rect
    else:
        # 图片票和占位页放 A4 页内，留 10mm 边距
        page = doc.new_page(width=A4_WIDTH_MM * MM, height=A4_HEIGHT_MM * MM)
        slot = pymupdf.Rect(10 * MM, 10 * MM, (A4_WIDTH_MM - 10) * MM, (A4_HEIGHT_MM - 10) * MM)
        if sheet["kind"] == "image":
            _draw_image(page, sheet, slot)
        else:
            _draw_placeholder(page, sheet, slot)
    if tags:
        _draw_tag(page, sheet, slot)


def _draw_image(page, sheet: dict, slot: pymupdf.Rect) -> None:
    try:
        pixmap = pymupdf.Pixmap(str(sheet["path"]))
        target = _fit_rect(pixmap.width, pixmap.height, slot)
        page.insert_image(target, filename=str(sheet["path"]))
    except Exception:
        _draw_placeholder(page, {**sheet, "note": "图片文件无法读取"}, slot)


def _draw_placeholder(page, sheet: dict, slot: pymupdf.Rect) -> None:
    shape = page.new_shape()
    shape.draw_rect(slot)
    shape.finish(color=(0.6, 0.6, 0.6), width=0.6)
    shape.commit()
    total = sheet.get("total_cents")
    lines = [
        sheet.get("note") or "无可打印文件",
        f"发票号码：{sheet.get('invoice_number') or '—'}",
        f"销售方：{sheet.get('seller_name') or '—'}",
        f"开票日期：{sheet['issue_date'].isoformat() if sheet.get('issue_date') else '—'}",
        f"价税合计：{f'¥{total // 100:,}.{total % 100:02d}' if total is not None else '—'}",
        f"分类：{sheet.get('category') or '其他'}",
    ]
    y = slot.y0 + 14 * MM
    for index, line in enumerate(lines):
        fontsize = 13 if index == 0 else 11
        width = pymupdf.get_text_length(line, fontname=FONT, fontsize=fontsize)
        page.insert_text(((slot.x0 + slot.x1 - width) / 2, y), line, fontname=FONT, fontsize=fontsize)
        y += 9 * MM


def _draw_tag(page, sheet: dict, slot: pymupdf.Rect) -> None:
    """核对角标：序号 / 分类 / 金额，贴在格子左上角，白底黑框压住票面一角。"""
    total = sheet.get("total_cents") or 0
    text = f"{sheet['seq']} {sheet.get('category') or '其他'} ¥{total // 100:,}.{total % 100:02d}"
    fontsize = 9
    width = pymupdf.get_text_length(text, fontname=FONT, fontsize=fontsize) + 6
    rect = pymupdf.Rect(slot.x0, slot.y0, slot.x0 + width, slot.y0 + 14)
    shape = page.new_shape()
    shape.draw_rect(rect)
    shape.finish(color=(0, 0, 0), fill=(1, 1, 1), width=0.6)
    shape.commit()
    page.insert_text((rect.x0 + 3, rect.y0 + 10.5), text, fontname=FONT, fontsize=fontsize)
