"""有文字层的 PDF 电子发票直读。见过两种版面：

  数电票（layout_type 记为 esh_pdf）  210×140 ~ 184 mm，购买方/销售方左右两栏，20 位号码，无发票代码
  旧式增值税电子发票（vat_pdf）        215×139 mm，购买方/销售方上下排列，10/12 位代码 + 8 位号码，有校验码和密码区

版面还原的坑，都是在真实票据上踩到的。改这里之前先跑 tests/test_parsing_samples.py：

  - 文字先做 NFKC 归一化：有的票把“子”嵌成康熙部首，全角冒号、全角空格也会变半角
  - 同一行的标签和值可能上下错开 1~3pt，不能只按 y 排序判断左右
  - 税号、票号可能被切成两个词，要把整栏文字拼起来再取
  - 税号的首位有时被画了两遍，和标签末尾在 x 上重叠，要按重叠去重
  - 表头“金额”和“税率/征收率”可能被合并成一个词；上下排列的旧式票，页脚是逐字输出的
"""

import re
from pathlib import Path

import pymupdf

from app.parsing.common import norm, parse_date, tax_id_in
from app.parsing.errors import UnreadableInvoice
from app.parsing.types import ParsedInvoice, ParsedItem
from app.utils.money import normalize_rate, to_cents, to_decimal

MM = 72 / 25.4
ROW_TOL = 3.0  # y 坐标相差不超过这么多 pt 的词视为同一行
COL_GAP = 10.0  # 同一行里词间距超过这么多 pt 视为分栏
NAME_ROW_TOL = 8.0  # 两个“名称”标签的 y 相差不超过这么多视为左右两栏
MIN_TEXT = 20  # 少于这么多字认为没有文字层

TITLE = re.compile(
    r"电子发票\s*[（(][^）)\n]{2,14}[）)]"
    r"|增值税电子(?:普通|专用)发票"
    r"|[^│\n]{0,4}通行费[^│\n]{0,6}发票"
)
# 项目名称：星号中间是税收分类简称，后面是名称
ITEM = re.compile(r"\*([\u4e00-\u9fa5]{2,12})\*(.*)")
NAME_LABEL = re.compile(r"^[购销]?名\s*称\s*[:：]\s*(.*)$")
# 名称过长会折到下一行；下一行出现这些就说明名称已经结束
NAME_END = re.compile(r"统一社会信用代码|纳税人识别号|地址|开户行|^[购销买方售信息区备密码]$")
ITEM_COLUMNS = [  # (表头关键字, 列名)，靠前的优先
    ("价税合计", "价税合计"),
    ("税率", "税率"),
    ("税额", "税额"),
    ("金额", "金额"),
    ("单价", "单价"),
    ("数量", "数量"),
    ("单位", "单位"),
    ("规格型号", "规格型号"),
    ("车牌号", "车牌号"),
    ("类型", "类型"),
    ("通行日期起", "通行日期起"),
    ("通行日期止", "通行日期止"),
]
UPPER_DIGITS = "壹贰叁肆伍陆柒捌玖零拾佰仟万亿元圆角分整"


def _tax_cents(raw: str | None) -> int | None:
    """税额栏读数：免税/不征税发票印的是 "***"（前面可能还有 ¥），税额按 0 分处理；其他走 to_cents。"""
    if raw is not None and raw.strip().replace("¥", "").replace("￥", "").strip() == "***":
        return 0
    return to_cents(raw)


def group_rows(words: list, tol: float = ROW_TOL) -> list:
    """把 [(x0, y, x1, 词)] 按行归并：[(y, [(x0, x1, y, 词), ...]), ...]。"""
    rows = []
    for x0, y, x1, word in sorted(words, key=lambda t: (t[1], t[0])):
        if rows and abs(y - rows[-1][0]) <= tol:
            rows[-1][1].append((x0, x1, y, word))
        else:
            rows.append([y, [(x0, x1, y, word)]])
    return [(y, sorted(ws)) for y, ws in rows]


def pdf_rows(page: pymupdf.Page) -> list:
    return group_rows([(x0, y0, x1, norm(word)) for x0, y0, x1, y1, word, *_ in page.get_text("words")])


def row_text(words: list) -> str:
    """一行的文字，分栏处用“ │ ”隔开。"""
    parts, prev_x1 = [], None
    for x0, x1, _, word in words:
        if prev_x1 is not None and x0 - prev_x1 > COL_GAP:
            parts.append(" │ ")
        parts.append(word)
        prev_x1 = x1
    return "".join(parts)


def segments(words: list) -> list:
    """把一行的词按大间距切成段：[[x0, x1, 文本], ...]。

    有的票把同一字符画两遍（标签末尾的数字与后面号码的首位在 x 上重叠），只保留一个。
    """
    segs = []
    for x0, x1, _, word in words:
        if segs and x0 - segs[-1][1] <= COL_GAP:
            prev = segs[-1]
            if word and x0 < prev[1] - 0.5 and prev[2].endswith(word[0]):
                prev[2] = prev[2][:-1]
            prev[1] = max(prev[1], x1)
            prev[2] += word
        else:
            segs.append([x0, x1, word])
    return segs


def invoice_no(flat: list, flat_text: str, page_h: float) -> str | None:
    """数电票 20 位号码、旧式票 8 位号码。号码可能和标签在一个词里，也可能被切开。"""
    match = re.search(r"发票号码\s*[:：]?\s*(\d[\d ]{19,40})", flat_text)
    if match:
        return re.sub(r"\D", "", match.group(1))[:20]
    top = sorted((y, x0, w) for x0, y, x1, w in flat if re.fullmatch(r"\d{20}", w) and y <= page_h * 0.25)
    if top:
        return top[0][2]
    match = re.search(r"发票号码\s*[:：]?\s*(\d{8})", flat_text)
    return match.group(1) if match else None


def parties(flat: list, top: float, bottom: float, footer_y: float | None) -> dict:
    """购买方、销售方的名称和税号。先判断是左右两栏还是上下排列，再把每一边按行、按段拼起来取值。

    左右两栏（数电票）：两边都在明细表上方。
    上下排列（旧式票）：购买方在明细表上方，销售方在合计下方、页脚上方。
    """
    out = {"购买方": None, "购买方税号": None, "销售方": None, "销售方税号": None}
    hits = [(y, x0, x1, m.group(1)) for x0, y, x1, w in flat if (m := NAME_LABEL.match(w))]
    if top is None or bottom is None or len(hits) < 2:
        return out
    pairs = [(a, b) for a in hits for b in hits if a[1] < b[1] and abs(a[0] - b[0]) <= NAME_ROW_TOL]
    if pairs:
        split_x, split_y = min(pairs, key=lambda p: p[0][0])[1][1], None
    else:
        hits.sort()
        split_x, split_y = None, hits[1][0]
        bottom = footer_y if footer_y is not None else bottom
    region = [t for t in flat if top <= t[1] <= bottom]

    for index, key in ((0, "购买方"), (1, "销售方")):
        side = [t for t in region if ((t[0] < split_x) if split_x else (t[1] < split_y)) == (index == 0)]
        seg_rows = [(y, segments(ws)) for y, ws in group_rows(side)]
        for n, (name_y, segs) in enumerate(seg_rows):
            hit = next(
                ((sx0, m.group(1)) for sx0, _, s in segs if (m := re.search(r"名\s*称\s*[:：]\s*(.*)", s))), None
            )
            if hit is None:
                continue
            name_x0, parts = hit[0], [hit[1]]
            for y_below, below in seg_rows[n + 1 :]:  # 名称过长折到紧邻的下一行
                if y_below - name_y > 22:
                    break
                candidates = [s for sx0, _, s in below if sx0 >= name_x0 - 2]
                if not candidates:
                    continue
                first = candidates[0]
                # 下一行不再是名称的延续：出现了别的标签、没有汉字、或者带冒号
                if NAME_END.search(first) or not re.search(r"[\u4e00-\u9fa5]", first) or ":" in first:
                    break
                parts.append(first)
            out[key] = "".join(parts).strip() or None
            break
        out[key + "税号"] = _tax_id_of(seg_rows)
    return out


# 带税号标签的一行，取冒号后面的内容
_TAX_ID_ROW = re.compile(r"(?:统一社会信用代码|纳税人识别号)\s*[:：]?\s*(.*)$")
# 明细表之前、不属于购销方信息块的行。找税号时跳过它们
_NOT_PARTY_ROW = re.compile(r"开票日期|发票号码|发票代码|校验码|密\s*码|合\s*计|收款人|开票人|复核人|备\s*注")


def _tax_id_of(seg_rows: list) -> str | None:
    """购销方的税号。优先认带标签那一行冒号后面的内容；那里没有，才在这块文字里找，
    并且跳过开票日期、发票号码这些行：个人抬头的票税号栏是空的，同一栏里紧挨着的就是发票号码，
    不跳过的话会把票号当成税号。"""
    for _, segs in seg_rows:
        match = _TAX_ID_ROW.search(" ".join(s[2] for s in segs))
        if match:
            found = tax_id_in(match.group(1))
            if found:
                return found
    rest = "\n".join(
        " ".join(s[2] for s in segs) for _, segs in seg_rows if not _NOT_PARTY_ROW.search(" ".join(s[2] for s in segs))
    )
    return tax_id_in(rest)


def item_rows(rows: list) -> list:
    """明细行：表头各列按 x 区间划分，数值按中心点归列。"""
    header_index = next(
        (i for i, (_, ws) in enumerate(rows) if any("项目名称" in w or "货物或应税劳务" in w for _, _, _, w in ws)),
        None,
    )
    if header_index is None:
        return []
    cells = []  # 相邻很近的单字表头合并成一个单元格（如“单”“位”）
    for x0, x1, _, w in rows[header_index][1]:
        w = w.replace(" ", "")
        if cells and x0 - cells[-1][1] < COL_GAP + 2 and len(cells[-1][2]) == 1 and len(w) == 1:
            cells[-1][1] = x1
            cells[-1][2] += w
        else:
            cells.append([x0, x1, w])
    named = [(x0, x1, next((name for key, name in ITEM_COLUMNS if key in w), None)) for x0, x1, w in cells]
    columns = []
    for i, (x0, x1, name) in enumerate(named):
        if name:
            left = (named[i - 1][1] + x0) / 2 if i > 0 else 0
            right = (x1 + named[i + 1][0]) / 2 if i + 1 < len(named) else 10**6
            columns.append((left, right, name))
    # 明细到“合计”那一行为止。旧式票的页脚是逐字输出的，所以单个字也要认
    end_index = next(
        (i for i in range(header_index + 1, len(rows)) if any(w in ("合", "计", "合计") for _, _, _, w in rows[i][1])),
        len(rows),
    )
    out = []
    for _, ws in rows[header_index + 1 : end_index]:
        hit = next(((x0, x1, w) for x0, x1, _, w in ws if ITEM.search(w)), None)
        if hit is None:
            continue
        x0, x1, w = hit
        m = ITEM.search(w)
        row = {"税收分类简称": m.group(1), "项目名称": m.group(2)}
        for wx0, wx1, _, text in ws:
            if wx0 < x1 - 1:
                continue
            center = (wx0 + wx1) / 2
            column = next((name for left, right, name in columns if left <= center < right), None)
            row[column or "其他"] = text
        out.append(row)
    return out


def extract_fields(rows: list, page_h: float) -> dict:
    """从按行归并好的词里取出各字段，都是票面上的原始写法。"""
    flat = [(x0, y, x1, w) for _, ws in rows for x0, x1, y, w in ws]
    joined = "\n".join(row_text(ws) for _, ws in rows).replace(" │ ", " ")
    flat_text = " ".join(joined.split())

    def first(pattern: str):
        m = re.search(pattern, flat_text)
        return m.group(1) if m else None

    header_y = next((ry for ry, ws in rows if any("项目名称" in w for _, _, _, w in ws)), None)
    footer_y = next(
        (
            ry
            for ry, ws in rows
            if ry > (header_y or 0) and any(k in "".join(w for _, _, _, w in ws) for k in ("收款人", "开票人"))
        ),
        None,
    )
    fields = {"发票号码": invoice_no(flat, flat_text, page_h)}
    fields["发票代码"] = first(r"发票代码\s*[:：]?\s*(\d{10,12})")
    fields["校验码"] = first(r"校\s*验\s*码\s*[:：]?\s*([\d ]{20,})")
    m = re.search(r"开票日期\s*[:：]?\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", flat_text)
    fields["开票日期"] = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None
    # 合计行：金额和税额各带一个货币符号，两个数的左右顺序在不同版面上不一样。
    # 红字发票的金额是负数：负号有半角 -、全角 －、数学减号 − 三种写法，负号可以在 ¥ 之前
    # （-¥26.51）也可以在之后（¥-26.51）；免税/不征税发票的税额栏印的是 "***"，
    # "***" 前面可能没有 ¥（合计 ¥26.51 ***），税额按 0 分处理（见 _tax_cents）。
    _sign = r"[-－−]?"
    _amount = rf"{_sign}[¥￥]?\s*{_sign}[\d,]+\.\d{{2}}"
    _tax = rf"(?:{_amount}|\*\*\*)"
    # 金额和税额之间的 ¥ 单独吃掉：税额是 "***" 时它前面可能有 ¥（¥***）也可能没有（***），
    # 两种写法都要认；税额是金额时 ¥ 留在税额组里也不影响 to_cents
    m = re.search(rf"合\s*计\s*({_amount})\s*[¥￥]?\s*({_tax})", flat_text)
    if m is None:
        m = re.search(rf"({_amount})\s*[¥￥]?\s*({_tax})\s*合\s*计", flat_text)
    fields["合计金额"], fields["合计税额"] = (m.group(1), m.group(2)) if m else (None, None)
    fields["价税合计(小写)"] = first(rf"[（(]\s*小写\s*[)）]\s*[:：]?\s*({_amount})")
    fields["价税合计(大写)"] = first(rf"[（(]\s*大写\s*[)）]\s*[:：]?\s*[¥￥]?\s*([{UPPER_DIGITS}]+)")
    label_ys = [y for _, y, _, w in flat if NAME_LABEL.match(w)]
    fields.update(parties(flat, min(label_ys) - 20 if header_y is not None and label_ys else None, header_y, footer_y))
    fields["项目"] = item_rows(rows)
    return fields


def build_invoice(fields: dict, title: str, page_count: int, width_mm: float, height_mm: float) -> ParsedInvoice:
    """把原始字段转成整数分和日期，组装成解析结果。"""
    number, code = fields.get("发票号码"), fields.get("发票代码")
    items = []
    for row in fields["项目"]:
        amount, tax = to_cents(row.get("金额")), _tax_cents(row.get("税额"))
        items.append(
            ParsedItem(
                name=(row.get("项目名称") or "").strip(),
                tax_category=row.get("税收分类简称"),
                spec=row.get("规格型号"),
                quantity=to_decimal(row.get("数量")),
                unit_price=to_decimal(row.get("单价")),
                tax_rate=normalize_rate(row.get("税率")),
                amount_cents=amount,
                tax_cents=tax,
                total_cents=amount + tax if amount is not None and tax is not None else None,
                extra={key: row[key] for key in ("单位", "车牌号", "类型", "通行日期起", "通行日期止") if row.get(key)},
            )
        )
    extra = {"校验码": value} if (value := fields.get("校验码")) else {}
    for item in items:  # 通行费这类票种特有的字段记在发票上
        for key in ("车牌号", "类型", "通行日期起", "通行日期止"):
            if item.extra.get(key) and key not in extra:
                extra[key] = item.extra[key]
    total = to_cents(fields.get("价税合计(小写)"))
    # 免税/不征税发票税额栏是 "***"：_tax_cents 按 0 分处理，而不是记成缺失
    tax_cents = _tax_cents(fields.get("合计税额"))
    return ParsedInvoice(
        layout_type="vat_pdf" if code or (number and len(number) == 8) else "esh_pdf",
        invoice_type=_invoice_type(title),
        invoice_number=number,
        invoice_code=code,
        seller_name=_clip(fields.get("销售方")),
        seller_tax_no=fields.get("销售方税号"),
        buyer_name=_clip(fields.get("购买方")),
        buyer_tax_no=fields.get("购买方税号"),
        issue_date=parse_date(fields.get("开票日期")),
        amount_cents=to_cents(fields.get("合计金额")),
        tax_cents=tax_cents,
        total_cents=total,
        total_in_words=fields.get("价税合计(大写)"),
        is_red=total is not None and total < 0,
        items=items,
        extra=extra,
        page_count=page_count,
        page_width_mm=round(width_mm, 1),
        page_height_mm=round(height_mm, 1),
    )


def _invoice_type(title: str) -> str | None:
    inner = re.search(r"电子发票\s*[（(]([^）)]+)[）)]", title)
    if inner:
        return "数电票专票" if "专用" in inner.group(1) else "数电票普票"
    if "增值税电子" in title:
        return "增值税电子专用发票" if "专用" in title else "增值税电子普通发票"
    if "通行费" in title:
        return "通行费发票"
    return title[:32] or None


def _clip(text: str | None) -> str | None:
    return text[:128] if text else None


def parse_pdf(source: bytes | Path) -> ParsedInvoice:
    """读一份 PDF 发票。source 是文件内容，或者磁盘上的路径（按路径打开，不把整个文件读进内存）。"""
    try:
        if isinstance(source, bytes):
            doc = pymupdf.open(stream=source, filetype="pdf")
        else:
            doc = pymupdf.open(filename=str(source), filetype="pdf")
    except Exception as exc:  # PyMuPDF 对坏文件抛的异常类型很杂，一律当作读不出
        raise UnreadableInvoice("unknown", "PDF 文件打不开，可能已损坏") from exc
    with doc:
        if doc.needs_pass:
            doc.authenticate("")  # 有的票设了空密码的使用限制
        if doc.is_encrypted:
            raise UnreadableInvoice("unknown", "PDF 设了密码，打不开")
        page = doc[0]
        page_count, rect = doc.page_count, page.rect
        text = norm(page.get_text())
        if len(re.sub(r"\s", "", text)) < MIN_TEXT:
            raise UnreadableInvoice("image", "PDF 里没有文字层（扫描件或照片），需要人工填写")
        title = TITLE.search(text)
        if title is None:
            raise UnreadableInvoice("unknown", "不认识的票据版式，需要人工填写")
        try:
            fields = extract_fields(pdf_rows(page), rect.height)
        except Exception as exc:
            raise UnreadableInvoice("unknown", "票据版式读不出来，需要人工填写") from exc
    return build_invoice(fields, title.group(0), page_count, rect.width / MM, rect.height / MM)
