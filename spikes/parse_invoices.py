"""票据解析技术验证：直读样本里的 PDF / XML，报告版面和字段的提取情况。

用法：
    python -I parse_invoices.py <样本目录> [--out 报告.json]
    python -I parse_invoices.py <单个文件> --dump     # 逐行打印文本、坐标和词边界，用来摸清版面

已见过的版面：
  数电票 PDF      210×140 ~ 184 mm，购买方/销售方左右两栏，20 位号码，无发票代码
  旧式增值税电子票 215×139 mm，购买方/销售方上下排列，10/12 位代码 + 8 位号码，有校验码和密码区
  数电票 XML     EInvoice 根节点，字段全结构化

验证中踩到的坑（正式实现要保留这些处理）：
  - 文字要做 NFKC 归一化：有的票把“子”嵌成康熙部首，全角冒号、全角空格也会变半角
  - 同一行的标签和值可能上下错开 1~3pt，不能只按 y 排序判断左右
  - 税号、票号可能被切成两个词，要把整栏文字拼起来再取
"""
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

import pymupdf
from lxml import etree

sys.stdout.reconfigure(encoding="utf-8")

MM = 72 / 25.4
ROW_TOL = 3.0      # y 坐标相差不超过这么多 pt 的词视为同一行
COL_GAP = 10.0     # 同一行里词间距超过这么多 pt 视为分栏
NAME_ROW_TOL = 8.0  # 两个“名称”标签的 y 相差不超过这么多视为左右两栏

TITLE = re.compile(
    r"电子发票\s*[（(][^）)\n]{2,14}[）)]"
    r"|增值税电子(?:普通|专用)发票"
    r"|[^│\n]{0,4}通行费[^│\n]{0,6}发票"
)
ITEM = re.compile(r"\*([\u4e00-\u9fa5]{2,12})\*(.*)")
TAX_ID = re.compile(r"(?<![A-Z0-9])[A-Z0-9]{15,20}(?![A-Z0-9])")
NAME_LABEL = re.compile(r"^[购销]?名\s*称\s*[:：]\s*(.*)$")
NAME_END = re.compile(r"统一社会信用代码|纳税人识别号|地址|开户行|^[购销买方售信息区备密码]$")
UPPER_CN = "壹贰叁肆伍陆柒捌玖零拾佰仟万亿元圆角分整"
COLUMNS = [  # (表头关键字, 列名)，靠前的优先
    ("价税合计", "价税合计"), ("税率", "税率"), ("税额", "税额"), ("金额", "金额"),
    ("单价", "单价"), ("数量", "数量"), ("单位", "单位"), ("规格型号", "规格型号"),
    ("车牌号", "车牌号"), ("类型", "类型"), ("通行日期起", "通行日期起"), ("通行日期止", "通行日期止"),
]


def norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def open_pdf(path: Path) -> pymupdf.Document:
    doc = pymupdf.open(path)
    if doc.needs_pass:
        doc.authenticate("")
    return doc


def to_cents(s: str | None) -> int | None:
    if s is None:
        return None
    try:
        return round(float(s.replace(",", "")) * 100)
    except ValueError:
        return None


# 统一社会信用代码（GB 32100-2015）：31 个字符、17 位权重，第 18 位是校验位
USCC_CHARS = "0123456789ABCDEFGHJKLMNPQRTUWXY"
USCC_WEIGHTS = [1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28]


def uscc_valid(code: str) -> bool:
    if len(code) != 18 or any(c not in USCC_CHARS for c in code):
        return False
    check = 31 - sum(USCC_CHARS.index(c) * w for c, w in zip(code[:17], USCC_WEIGHTS)) % 31
    return code[17] == USCC_CHARS[0 if check == 31 else check]


def find_tax_id(text: str) -> str | None:
    """税号可能和标签粘在一个词里、也可能被切开，长度不可靠。
    先找紧跟在标签后面的、校验位正确的 18 位代码；再退而求其次。"""
    runs = re.findall(r"(?:统一社会信用代码|纳税人识别号)\s*[:：/]?\s*([A-Z0-9]{15,24})", text)
    runs += re.findall(r"(?<![A-Z0-9])[A-Z0-9]{15,20}(?![A-Z0-9])", text)
    for run in runs:
        for i in range(len(run) - 17):
            if uscc_valid(run[i:i + 18]):
                return run[i:i + 18]
    m = TAX_ID.search(text)
    return m.group(0) if m else None


# ---------------------------------------------------------------- PDF：版面还原

def group_rows(words: list, tol: float = ROW_TOL) -> list:
    """把 [(x0, y, x1, w)] 按行归并：[(y, [(x0, x1, y, w), ...]), ...]。"""
    rows = []
    for x0, y, x1, w in sorted(words, key=lambda t: (t[1], t[0])):
        if rows and abs(y - rows[-1][0]) <= tol:
            rows[-1][1].append((x0, x1, y, w))
        else:
            rows.append([y, [(x0, x1, y, w)]])
    return [(y, sorted(ws)) for y, ws in rows]


def pdf_rows(page: pymupdf.Page) -> list:
    return group_rows([(x0, y0, x1, norm(word)) for x0, y0, x1, y1, word, *_ in page.get_text("words")])


def row_text(words: list) -> str:
    parts, prev_x1 = [], None
    for x0, x1, _, w in words:
        if prev_x1 is not None and x0 - prev_x1 > COL_GAP:
            parts.append(" │ ")
        parts.append(w)
        prev_x1 = x1
    return "".join(parts)


# ---------------------------------------------------------------- PDF：字段

def invoice_no(flat: list, flat_text: str, page_h: float) -> str | None:
    """数电票 20 位号码、旧式票 8 位号码。号码可能和标签在一个词里，也可能被切开。"""
    m = re.search(r"发票号码\s*[:：]?\s*(\d[\d ]{19,40})", flat_text)
    if m:
        return re.sub(r"\D", "", m.group(1))[:20]
    top = sorted((y, x0, w) for x0, y, x1, w in flat
                 if re.fullmatch(r"\d{20}", w) and y <= page_h * 0.25)
    if top:
        return top[0][2]
    m = re.search(r"发票号码\s*[:：]?\s*(\d{8})", flat_text)
    return m.group(1) if m else None


def segments(words: list) -> list:
    """把一行的词按大间距切成段：[[x0, x1, 文本], ...]。

    有的票把同一字符画两遍（标签末尾的数字与后面号码的首位在 x 上重叠），只保留一个。
    """
    segs = []
    for x0, x1, _, w in words:
        if segs and x0 - segs[-1][1] <= COL_GAP:
            prev = segs[-1]
            if w and x0 < prev[1] - 0.5 and prev[2].endswith(w[0]):
                prev[2] = prev[2][:-1]
            prev[1] = max(prev[1], x1)
            prev[2] += w
        else:
            segs.append([x0, x1, w])
    return segs


def parties(flat: list, top: float, bottom: float, footer_y: float | None) -> dict:
    """购买方、销售方的名称和税号。先判断是左右两栏还是上下排列，再把每一边按行、按段拼起来取值。

    左右两栏（数电票）：两边都在明细表上方。
    上下排列（旧式票）：购买方在明细表上方，销售方在合计下方、页脚上方。
    """
    out = {"购买方": None, "购买方税号": None, "销售方": None, "销售方税号": None}
    if top is None or bottom is None:
        return out
    hits = [(y, x0, x1, m.group(1)) for x0, y, x1, w in flat if (m := NAME_LABEL.match(w))]
    if len(hits) < 2:
        return out
    pairs = [(a, b) for a in hits for b in hits if a[1] < b[1] and abs(a[0] - b[0]) <= NAME_ROW_TOL]
    if pairs:
        split_x, split_y = min(pairs, key=lambda p: p[0][0])[1][1], None
    else:
        hits.sort()
        split_x, split_y = None, hits[1][0]
        bottom = footer_y if footer_y is not None else bottom
    region = [(x0, y, x1, w) for x0, y, x1, w in flat if top <= y <= bottom]

    for idx, key in ((0, "购买方"), (1, "销售方")):
        side = [t for t in region if ((t[0] < split_x) if split_x else (t[1] < split_y)) == (idx == 0)]
        seg_rows = [(y, segments(ws)) for y, ws in group_rows(side)]
        text = "\n".join(" ".join(s[2] for s in segs) for _, segs in seg_rows)
        for n, (name_y, segs) in enumerate(seg_rows):
            hit = next(((sx0, m.group(1)) for sx0, _, s in segs
                        if (m := re.search(r"名\s*称\s*[:：]\s*(.*)", s))), None)
            if hit is None:
                continue
            name_x0, parts = hit[0], [hit[1]]
            for y_below, below in seg_rows[n + 1:]:      # 名称过长折到紧邻的下一行
                if y_below - name_y > 22:
                    break
                cand = [s for sx0, _, s in below if sx0 >= name_x0 - 2]
                if not cand:
                    continue
                if NAME_END.search(cand[0]) or not re.search(r"[\u4e00-\u9fa5]", cand[0]) or ":" in cand[0]:
                    break
                parts.append(cand[0])
            out[key] = "".join(parts).strip() or None
            break
        out[key + "税号"] = find_tax_id(text)
    return out


def items(rows: list) -> list:
    """明细行：表头各列按 x 区间划分，数值按中心点归列。"""
    hdr_i = next((i for i, (_, ws) in enumerate(rows)
                  if any("项目名称" in w or "货物或应税劳务" in w for _, _, _, w in ws)), None)
    if hdr_i is None:
        return []
    cells = []       # 相邻很近的表头词合并成一个单元格（如“单”“位”）
    for x0, x1, _, w in rows[hdr_i][1]:
        w = w.replace(" ", "")
        if cells and x0 - cells[-1][1] < COL_GAP + 2 and len(cells[-1][2]) == 1 and len(w) == 1:
            cells[-1][1] = x1
            cells[-1][2] += w
        else:
            cells.append([x0, x1, w])
    cols = []
    named = [(x0, x1, next((n for k, n in COLUMNS if k in w), None)) for x0, x1, w in cells]
    for i, (x0, x1, name) in enumerate(named):
        if name:
            left = (named[i - 1][1] + x0) / 2 if i > 0 else 0
            right = (x1 + named[i + 1][0]) / 2 if i + 1 < len(named) else 10 ** 6
            cols.append((left, right, name))
    end_i = next((i for i in range(hdr_i + 1, len(rows))
                  if any(w in ("合", "计", "合计") for _, _, _, w in rows[i][1])), len(rows))
    out = []
    for _, ws in rows[hdr_i + 1:end_i]:
        hit = next(((x0, x1, w) for x0, x1, _, w in ws if ITEM.search(w)), None)
        if hit is None:
            continue
        x0, x1, w = hit
        m = ITEM.search(w)
        it = {"分类简称": m.group(1), "名称": m.group(2)}
        for wx0, wx1, _, t in ws:
            if wx0 < x1 - 1:
                continue
            cx = (wx0 + wx1) / 2
            col = next((name for left, right, name in cols if left <= cx < right), None)
            it[col or "其他"] = t
        out.append(it)
    return out


def pdf_fields(rows: list, page_h: float) -> dict:
    flat = [(x0, y, x1, w) for _, ws in rows for x0, x1, y, w in ws]
    joined = "\n".join(row_text(ws) for _, ws in rows).replace(" │ ", " ")
    flat_text = " ".join(joined.split())

    def first(pattern: str):
        m = re.search(pattern, flat_text)
        return m.group(1) if m else None

    header_y = next((ry for ry, ws in rows if any("项目名称" in w for _, _, _, w in ws)), None)
    footer_y = next((ry for ry, ws in rows if ry > (header_y or 0)
                     and any(k in "".join(w for _, _, _, w in ws) for k in ("收款人", "开票人"))), None)
    f = {"发票号码": invoice_no(flat, flat_text, page_h)}
    f["发票代码"] = first(r"发票代码\s*[:：]?\s*(\d{10,12})")
    f["校验码"] = first(r"校\s*验\s*码\s*[:：]?\s*([\d ]{20,})")
    m = re.search(r"开票日期\s*[:：]?\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", flat_text)
    f["开票日期"] = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None
    m = (re.search(r"合\s*计\s*[¥￥]\s*([\d,]+\.\d{2})\s*[¥￥]\s*([\d,]+\.\d{2})", flat_text)
         or re.search(r"[¥￥]\s*([\d,]+\.\d{2})\s*[¥￥]\s*([\d,]+\.\d{2})\s*合\s*计", flat_text))
    f["合计金额"], f["合计税额"] = (m.group(1), m.group(2)) if m else (None, None)
    f["价税合计(小写)"] = first(r"[（(]\s*小写\s*[)）]\s*[:：]?\s*[¥￥]?\s*([\d,]+\.\d{2})")
    f["价税合计(大写)"] = first(rf"[（(]\s*大写\s*[)）]\s*[:：]?\s*[¥￥]?\s*([{UPPER_CN}]+)")
    f.update(parties(flat, header_y and min(y for _, y, _, w in flat if NAME_LABEL.match(w)) - 20,
                     header_y, footer_y))
    f["项目"] = items(rows)

    # 勾稽：明细行金额、税额之和应等于合计，合计之和应等于价税合计
    sums = {"金额": 0, "税额": 0}
    for it in f["项目"]:
        for k in sums:
            v = to_cents(it.get(k))
            sums[k] = None if v is None or sums[k] is None else sums[k] + v
    total = to_cents(f["价税合计(小写)"])
    f["勾稽"] = (sums["金额"] + sums["税额"] == total) if None not in sums.values() and total is not None else None
    return f


def inspect_pdf(path: Path) -> dict:
    doc = open_pdf(path)
    page = doc[0]
    rows = pdf_rows(page)
    m = TITLE.search(norm(page.get_text()))
    return {
        "文件": path.name,
        "大小KB": round(path.stat().st_size / 1024, 1),
        "sha256": sha256(path),
        "票种": m.group(0) if m else None,
        "页数": doc.page_count,
        "页面mm": f"{page.rect.width / MM:.1f}×{page.rect.height / MM:.1f}",
        "加密": doc.is_encrypted,
        "行数": len(rows),
        "字段": pdf_fields(rows, page.rect.height),
    }


# ---------------------------------------------------------------- XML

def xml_leaves(path: Path) -> list:
    """返回 [(路径, 文本)]。禁用外部实体和网络。"""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, remove_comments=True)
    root = etree.parse(str(path), parser).getroot()
    out = []
    for el in root.iter():
        if len(el) == 0 and (el.text or "").strip():
            chain = [etree.QName(a).localname for a in reversed(list(el.iterancestors()))]
            chain.append(etree.QName(el).localname)
            out.append(("/".join(chain), el.text.strip()))
    return out


XML_FIELDS = {
    "Header/EIid": "发票号码",
    "TaxSupervisionInfo/IssueTime": "开票日期",
    "BuyerInformation/BuyerName": "购买方",
    "BuyerInformation/BuyerIdNum": "购买方税号",
    "SellerInformation/SellerName": "销售方",
    "SellerInformation/SellerIdNum": "销售方税号",
    "BasicInformation/TotalAmWithoutTax": "合计金额",
    "BasicInformation/TotalTaxAm": "合计税额",
    "BasicInformation/TotalTax-includedAmount": "价税合计(小写)",
    "BasicInformation/TotalTax-includedAmountInChinese": "价税合计(大写)",
}
XML_ITEM = {
    "ItemName": "项目名称", "TaxClassificationCode": "税收分类编码", "TaxRate": "税率",
    "Amount": "金额", "ComTaxAm": "税额", "TotaltaxIncludedAmount": "价税合计", "Quantity": "数量",
}


def inspect_xml(path: Path) -> dict:
    leaves = xml_leaves(path)
    f, labels, its = {}, [], []
    for p, v in leaves:
        for suffix, name in XML_FIELDS.items():
            if p.endswith(suffix):
                f.setdefault(name, v)
        if p.endswith("EInvoiceType/LabelName") or p.endswith("GeneralOrSpecialVAT/LabelName"):
            labels.append(v)
        if "/IssuItemInformation/" in p:
            key = p.rsplit("/", 1)[-1]
            if key == "ItemName":
                its.append({})
            if key in XML_ITEM and its:
                its[-1][XML_ITEM[key]] = v
        if p.endswith("InIssuType/LabelCode"):
            f["红字发票"] = v == "N"
    f["项目"] = its
    total = to_cents(f.get("价税合计(小写)"))
    parts = [(to_cents(it.get("金额")), to_cents(it.get("税额"))) for it in its]
    f["勾稽"] = (sum(a + b for a, b in parts) == total) if parts and all(None not in p for p in parts) and total is not None else None
    return {
        "文件": path.name,
        "大小KB": round(path.stat().st_size / 1024, 1),
        "sha256": sha256(path),
        "票种": "电子发票（" + labels[-1] + "）" if labels else None,
        "页数": None,
        "页面mm": None,
        "加密": False,
        "行数": len(leaves),
        "字段": f,
    }


# ---------------------------------------------------------------- 输出

def dump(path: Path) -> None:
    if path.suffix.lower() == ".pdf":
        doc = open_pdf(path)
        for pno, page in enumerate(doc):
            print(f"--- 第 {pno + 1} 页 {page.rect.width / MM:.1f}×{page.rect.height / MM:.1f} mm ---")
            for y, ws in pdf_rows(page):
                print(f"y={y:6.1f} x={ws[0][0]:6.1f}-{ws[-1][1]:6.1f}  " + "".join(f"[{x0:.0f}]{w}" for x0, x1, _, w in ws))
    elif path.suffix.lower() == ".xml":
        for p, v in xml_leaves(path):
            print(f"{p} = {v[:60]}")


def show(i: int, r: dict) -> None:
    f = r["字段"]
    print(f"[{i:02d}] {r['文件']}  ({r['大小KB']} KB)")
    print(f"     票种: {r.get('票种')} | 页面: {r.get('页面mm')} mm | 文本行: {r.get('行数')}")
    print(f"     发票号码: {f.get('发票号码')} | 开票日期: {f.get('开票日期')} | 发票代码: {f.get('发票代码')}")
    print(f"     购买方: {f.get('购买方')} ({f.get('购买方税号')})")
    print(f"     销售方: {f.get('销售方')} ({f.get('销售方税号')})")
    print(f"     合计 金额 {f.get('合计金额')} / 税额 {f.get('合计税额')} | 价税合计 小写 {f.get('价税合计(小写)')} / 大写 {f.get('价税合计(大写)')} | 勾稽 {f.get('勾稽')}")
    print(f"     项目: {f.get('项目')}")
    missing = [k for k, v in f.items() if v in (None, "", []) and k not in ("发票代码", "校验码", "红字发票")]
    print(f"     未提取到: {missing or '无'}")


def main() -> None:
    args = sys.argv[1:]
    if "--dump" in args:
        dump(Path(args[0]))
        return
    root = Path(args[0])
    out = Path(args[args.index("--out") + 1]) if "--out" in args else None
    files = sorted(p for p in root.rglob("*") if p.suffix.lower() in {".pdf", ".xml"})
    report = [inspect_pdf(p) if p.suffix.lower() == ".pdf" else inspect_xml(p) for p in files]
    for i, r in enumerate(report, 1):
        show(i, r)
    if out:
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n报告已写入 {out}")


if __name__ == "__main__":
    main()
