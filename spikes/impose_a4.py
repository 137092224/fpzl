"""拼版技术验证：把发票 PDF 按每页 2 张（或 1 张）排到 A4 上，中间画裁剪虚线，可加核对角标。

用法：
    python -I impose_a4.py <输出.pdf> <每页张数 1|2> [--tags 分类:金额,分类:金额,...] <发票.pdf> [...]

每张发票的所有页依次排入；原文件只读不改，输出另存。
"""
import sys
from pathlib import Path

import pymupdf

sys.stdout.reconfigure(encoding="utf-8")

MM = 72 / 25.4
A4 = (210 * MM, 297 * MM)
MARGIN = 8 * MM     # 页边距
GAP = 8 * MM        # 两张票之间留给裁剪线的间距
TAG_H = 6 * MM      # 角标占的高度
INK = (0.10, 0.10, 0.45)
GREY = (0.45, 0.45, 0.45)


def load_sources(paths: list) -> list:
    """返回 [(文档, 页序号), ...]，并保持文档对象存活。"""
    slots = []
    for p in paths:
        doc = pymupdf.open(p)
        if doc.needs_pass:
            doc.authenticate("")
        for i in range(doc.page_count):
            slots.append((doc, i))
    return slots


def impose(out_path: Path, per_page: int, slots: list, tags: list) -> None:
    out = pymupdf.open()
    usable_h = A4[1] - 2 * MARGIN - GAP * (per_page - 1)
    slot_h = usable_h / per_page
    for start in range(0, len(slots), per_page):
        page = out.new_page(width=A4[0], height=A4[1])
        for k, (doc, pno) in enumerate(slots[start:start + per_page]):
            n = start + k
            top = MARGIN + k * (slot_h + GAP)
            tag = tags[n] if n < len(tags) else None
            rect = pymupdf.Rect(MARGIN, top + (TAG_H if tag else 0), A4[0] - MARGIN, top + slot_h)
            page.show_pdf_page(rect, doc, pno, keep_proportion=True)
            if tag:
                page.insert_text((MARGIN, top + TAG_H - 1.6 * MM), f"#{n + 1:02d} {tag}",
                                 fontsize=8, fontname="china-s", color=INK)
            if per_page == 2 and k == 0 and start + 1 < len(slots):
                y = top + slot_h + GAP / 2
                page.draw_line((MARGIN, y), (A4[0] - MARGIN, y), color=GREY, width=0.5, dashes=(4, 3))
                label = "沿虚线裁剪"
                tw = len(label) * 3.6 * 2
                page.draw_rect(pymupdf.Rect(A4[0] / 2 - tw, y - 2.6, A4[0] / 2 + tw, y + 1.6), color=None, fill=(1, 1, 1))
                page.insert_text((A4[0] / 2 - len(label) * 3.6, y + 1.2), label,
                                 fontsize=7, fontname="china-s", color=GREY)
            if tag:
                scale = min(rect.width / doc[pno].rect.width, rect.height / doc[pno].rect.height)
                print(f"第 {out.page_count} 页 #{n + 1:02d} {tag}  原尺寸 {doc[pno].rect.width / MM:.0f}×{doc[pno].rect.height / MM:.0f} mm，缩放到 {scale:.0%}")
    out.save(out_path, garbage=3, deflate=True)
    print(f"已生成 {out_path}：{out.page_count} 页，排入 {len(slots)} 张票")


def main() -> None:
    args = sys.argv[1:]
    tags = []
    if "--tags" in args:
        i = args.index("--tags")
        tags = args[i + 1].split(",") if args[i + 1] else []
        del args[i:i + 2]
    out_path, per_page, sources = Path(args[0]), int(args[1]), args[2:]
    if per_page not in (1, 2):
        sys.exit("每页张数只能是 1 或 2")
    impose(out_path, per_page, load_sources(sources), tags)


if __name__ == "__main__":
    main()
