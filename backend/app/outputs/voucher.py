"""西玛费用报销单（210×110mm）和金蝶差旅费报销单（240×120mm）的套打 PDF。

生成与单据同尺寸的 PDF，打印时选 100% 比例。blank（白纸）画完整表单加数据，
overlay（套打）只画数据并按偏移平移，往预印单据上打。坐标都在 templates.py。

字体：默认用 PyMuPDF 内置的 china-s，不依赖服务器装了什么字体；但内置字体
不嵌入 PDF，打印端缺字体时字形/字宽可能漂移，影响 1mm 级套打精度。为此预留
嵌入字体配置：环境变量 ZPT_VOUCHER_FONT_PATH 或 build_voucher_pdf 的
font_path 参数指向一个中文字体文件（建议思源黑体/宋体等开源字体的单字面
ttf/otf），文件存在且可读时把该字体嵌入 PDF 并用它绘制和测宽；未配置、
文件不存在或字体损坏时回退 china-s，不中断生成。
"""

import os
from pathlib import Path

import pymupdf

from app.outputs.templates import DIGIT_LABELS, DIGIT_PLACES_CENTS, TEMPLATES
from app.utils.money import to_chinese_upper

MM = 72 / 25.4
FONT = "china-s"  # PyMuPDF 内置的简体中文字体，不依赖服务器装了什么字体
EMBEDDED_FONT_NAME = "zpt-voucher"  # 嵌入字体在 PDF 里的别名
FONT_PATH_ENV = "ZPT_VOUCHER_FONT_PATH"
# 市内/网约车关键词：常见网约车品牌 + 市内出行方式。“神州”只认“神州专车”，
# 免得把神州租车误判市内；“高德/曹操/首汽”等品牌名按网约车发票销方常见写法收。
CITY_KEYWORDS = (
    "出租",
    "出租车",
    "打车",
    "网约车",
    "网约",
    "专车",
    "快车",
    "顺风车",
    "滴滴",
    "T3出行",
    "享道出行",
    "安安用车",
    "阳光出行",
    "高德",
    "曹操",
    "首汽",
    "神州专车",
    "如祺",
    "哈啰",
    "花小猪",
    "地铁",
    "公交",
    "共享单车",
    "骑行",
    "市内",
    # 通用词：法定销方名往往不含 App 品牌词，但常含“××出行/××用车”
    # （如 T3 的销方“领行”、阳光出行等），靠通用词兜住这一类。
    "出行",
    "用车",
    "领行",
    "阳光",
)
# 长途关键词：铁路/航空/长途客运/轮渡/通行费，归车船费。注意不收裸“客运”：
# 网约车发票项目名多为标准“*运输服务*客运服务费”，裸“客运”会把打车票
# 全误归车船费；长途客运靠“长途/公路客运/道路客运”等明确词命中。
LONG_DISTANCE_KEYWORDS = (
    "火车",
    "高铁",
    "动车",
    "铁路",
    "机票",
    "航空",
    "飞机",
    "长途",
    "公路客运",
    "道路客运",
    "水路",
    "船",
    "轮渡",
    "通行费",
)
# 标准客运项目名：未命中长途词时含此字样，按网约车/市内交通处理。
PASSENGER_SERVICE_KEYWORDS = ("客运服务费", "客运服务")


def split_amount_digits(cents: int) -> list[str]:
    """金额分位入格：拆到 拾万/万/仟/佰/拾/元/角/分 八个格子。

    高位没数字的格子留空；元、角、分三格始终写数字（5 元写成 5、0、0，
    0.50 元写成 0、5、0），免得看错小数点位置。金额大到拾万格装不下
    （100 万元以上）时整格留空，由调用方把完整金额写在格子区上。
    """
    cents = abs(cents)
    if cents >= DIGIT_PLACES_CENTS[0] * 10:
        return [""] * len(DIGIT_PLACES_CENTS)
    digits = [str(cents // place % 10) for place in DIGIT_PLACES_CENTS]
    first_shown = len(digits) - 3  # 元位下标，元角分始终显示
    for index, digit in enumerate(digits):
        if digit != "0":
            first_shown = min(first_shown, index)
            break
    return [digit if index >= first_shown else "" for index, digit in enumerate(digits)]


def classify_transport(texts) -> str:
    """交通票分车船费还是市内交通费：4 级判定（AI-0 审查口径）。

    1. 命中市内关键词（品牌/通用“出行”“用车”/出租/地铁等）→ 市内交通费
       （“去火车站打车”里有火车也有打车，按打车算市内）；
    2. 命中明确长途关键词（火车/高铁/机票/长途/公路客运/轮渡/通行费等）
       → 车船费。必须排在第 3 级之前：“公路客运服务费”先命中“公路客运”，
       不能被“客运服务费”抢成市内；
    3. 未命中长途、但含标准项目名“客运服务/客运服务费”→ 市内交通费。
       网约车票销方常是法定公司名、不含品牌词，项目名就是
       “*运输服务*客运服务费”，靠这一级兜住；
    4. 其余兜底 → 车船费（差旅大额交通多半是长途，合计不丢金额；
       判错的可以在明细里改分类后重新生成）。
    """
    joined = " ".join(text for text in texts if text)
    if any(keyword in joined for keyword in CITY_KEYWORDS):
        return "市内交通费"
    if any(keyword in joined for keyword in LONG_DISTANCE_KEYWORDS):
        return "车船费"
    if any(keyword in joined for keyword in PASSENGER_SERVICE_KEYWORDS):
        return "市内交通费"
    return "车船费"


def refund_str(refund_cents: int) -> str:
    """应退（补）款字样。refund_cents = 报销合计 - 原借款（见 api/outputs.py）。

    报销 > 借款：公司补发员工，打印“应补 ¥差额”；报销 < 借款：员工退还
    公司，打印“应退 ¥差额”；相等：不退不补，只打印“¥0.00”。
    西玛、金蝶共用这一口径（docs/10 口径 C1）。
    """
    if refund_cents > 0:
        return f"应补 {yuan_str(refund_cents)}"
    if refund_cents < 0:
        return f"应退 {yuan_str(abs(refund_cents))}"
    return yuan_str(0)


def simaa_rows(category_totals: dict[str, int]) -> list[tuple[str, int]]:
    """西玛五类金额，直接取批次的五大类合计。"""
    return [(label, category_totals.get(label, 0)) for label in TEMPLATES["simaa"]["row_labels"]]


def kingdee_rows(
    category_totals: dict[str, int],
    *,
    long_distance_cents: int,
    city_cents: int,
    meal_allowance_cents: int,
    grand_total_cents: int,
) -> list[tuple[str, int]]:
    """金蝶五行：车船、市内、住宿、伙食补助、其他。

    伙食补助只算餐补部分（A 模式的 meal 补贴 + B2 餐饮格子的 allowance）；
    餐饮发票金额、加油、其他类都进“其他费用”，用总额减其余四行算，
    保证五行相加等于批次总额，不丢一分钱。
    """
    lodging = category_totals.get("住宿", 0)
    other = grand_total_cents - long_distance_cents - city_cents - lodging - meal_allowance_cents
    return [
        ("车船费", long_distance_cents),
        ("市内交通费", city_cents),
        ("住宿费", lodging),
        ("伙食补助", meal_allowance_cents),
        ("其他费用", other),
    ]


def yuan_str(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}¥{cents // 100:,}.{cents % 100:02d}"


class _VoucherFont:
    """一次生成用的字体：name 是 insert_text 的 fontname，measure 是测宽用的
    pymupdf.Font（嵌入字体时才有；内置 china-s 用 get_text_length 测）。"""

    def __init__(self, name: str, measure: pymupdf.Font | None = None):
        self.name = name
        self.measure = measure

    def text_length(self, text: str, fontsize: float) -> float:
        if self.measure is not None:
            return self.measure.text_length(text, fontsize)
        return pymupdf.get_text_length(text, fontname=self.name, fontsize=fontsize)


def _resolve_font(page, font_path: str | Path | None) -> _VoucherFont:
    """决定用嵌入字体还是内置 china-s，并把嵌入字体注册到页面上。

    font_path 显式传入时优先于环境变量 ZPT_VOUCHER_FONT_PATH；两者都没有、
    文件不存在或字体文件读不了时回退 china-s，保证套打总能生成。
    """
    candidate = font_path if font_path is not None else os.environ.get(FONT_PATH_ENV)
    if not candidate:
        # .env 里的 ZPT_VOUCHER_FONT_PATH 由 pydantic-settings 读进 Settings，
        # 不会进 os.environ，这里再兜底读一次
        try:
            from app.core.config import get_settings

            candidate = get_settings().zpt_voucher_font_path or None
        except Exception:
            candidate = None
    if candidate:
        path = Path(candidate)
        if path.is_file():
            try:
                measure = pymupdf.Font(fontfile=str(path))
                page.insert_font(fontname=EMBEDDED_FONT_NAME, fontfile=str(path))
            except Exception:
                return _VoucherFont(FONT)  # 字体文件损坏/不支持：回退内置字体
            return _VoucherFont(EMBEDDED_FONT_NAME, measure)
    return _VoucherFont(FONT)


def build_voucher_pdf(
    data: dict,
    voucher_type: str,
    mode: str = "blank",
    offset_x_mm: float = 0,
    offset_y_mm: float = 0,
    font_path: str | Path | None = None,
) -> bytes:
    """data 见 api/outputs.py 组装的字典；rows 是 [(行名, 金额分)]，顺序同模板。

    font_path 指向中文字体文件时嵌入该字体绘制（见模块 docstring 的字体
    说明）；为 None 时看环境变量 ZPT_VOUCHER_FONT_PATH，都没有则用内置
    china-s。
    """
    template = TEMPLATES[voucher_type]
    doc = pymupdf.open()
    try:
        page = doc.new_page(width=template["page_width_mm"] * MM, height=template["page_height_mm"] * MM)
        font = _resolve_font(page, font_path)
        if mode == "blank":
            _draw_form(page, template, font)
            dx = dy = 0.0  # 白纸模式没有预印格子要对，偏移不生效
        else:
            dx, dy = offset_x_mm * MM, offset_y_mm * MM
        _draw_data(page, template, data, dx, dy, font)
        return doc.tobytes()
    finally:
        doc.close()


def _draw_form(page, template: dict, font: _VoucherFont) -> None:
    """白纸模式的完整表单：标题、标签、表格线、分位格表头、签字栏。"""

    def text(x_mm, y_mm, value, fontsize=10, align="left"):
        if not value:
            return
        x = x_mm * MM
        if align != "left":
            width = font.text_length(value, fontsize)
            x -= width / 2 if align == "center" else width
        page.insert_text((x, y_mm * MM), value, fontname=font.name, fontsize=fontsize)

    center_x = template["page_width_mm"] / 2
    text(center_x, template["title_y_mm"], template["title"], template["title_fontsize"], "center")
    for _key, label, label_x, _value_x, _align in template["header_fields"]:
        text(label_x, template["header_y_mm"], label)
    if template["trip_y_mm"]:
        for _key, label, label_x, _value_x, _align in template["trip_fields"]:
            text(label_x, template["trip_y_mm"], label)
    table = template["table"]
    rows = len(template["row_labels"])
    top = table["header_y_mm"]
    bottom = top + table["header_height_mm"] + rows * table["row_height_mm"]
    shape = page.new_shape()
    shape.draw_rect(pymupdf.Rect(table["x0_mm"] * MM, top * MM, table["x1_mm"] * MM, bottom * MM))
    # 横线：表头下边和每行下边
    for index in range(rows):
        y = (top + table["header_height_mm"] + index * table["row_height_mm"]) * MM
        shape.draw_line(pymupdf.Point(table["x0_mm"] * MM, y), pymupdf.Point(table["x1_mm"] * MM, y))
    # 竖线：项目列、每个分位格、备注列
    verticals = [table["label_x1_mm"], table["note_x0_mm"]]
    verticals += [table["digit_x0_mm"] + index * table["digit_cell_width_mm"] for index in range(len(DIGIT_LABELS) + 1)]
    for x_mm in sorted(set(verticals)):
        shape.draw_line(pymupdf.Point(x_mm * MM, top * MM), pymupdf.Point(x_mm * MM, bottom * MM))
    shape.finish(color=(0, 0, 0), width=0.6)
    shape.commit()
    header_baseline = top + table["header_height_mm"] - 2
    text((table["x0_mm"] + table["label_x1_mm"]) / 2, header_baseline, "项目", 9, "center")
    for index, label in enumerate(DIGIT_LABELS):
        x = table["digit_x0_mm"] + (index + 0.5) * table["digit_cell_width_mm"]
        text(x, header_baseline, label, 8, "center")
    text((table["note_x0_mm"] + table["x1_mm"]) / 2, header_baseline, "备注", 9, "center")
    for index, label in enumerate(template["row_labels"]):
        y = _row_baseline(table, index)
        text(table["x0_mm"] + 3, y, label)
    for _key, label, label_x, y, _value_x in template["footer_fields"]:
        text(label_x, y, label)
    for label, x in template["signatures"]:
        text(x, template["signature_y_mm"], label)


def _row_baseline(table: dict, index: int) -> float:
    top = table["header_y_mm"] + table["header_height_mm"] + index * table["row_height_mm"]
    return top + table["row_height_mm"] - 2.2


def _draw_data(page, template: dict, data: dict, dx: float, dy: float, font: _VoucherFont) -> None:
    """只画数据。dx/dy 是套打偏移（pt），白纸模式为 0。"""

    def put(x_mm, y_mm, text, fontsize=10, align="left"):
        if not text:
            return
        x = x_mm * MM + dx
        if align != "left":
            width = font.text_length(text, fontsize)
            x -= width / 2 if align == "center" else width
        page.insert_text((x, y_mm * MM + dy), text, fontname=font.name, fontsize=fontsize)

    for key, _label, _label_x, value_x, align in template["header_fields"]:
        put(value_x, template["header_y_mm"], str(data.get(key) or ""), 10, align)
    if template["trip_y_mm"]:
        for key, _label, _label_x, value_x, align in template["trip_fields"]:
            put(value_x, template["trip_y_mm"], str(data.get(key) or ""), 10, align)
    table = template["table"]
    for index, (_label, cents) in enumerate(data.get("rows", [])):
        y = _row_baseline(table, index)
        digits = split_amount_digits(cents)
        if not any(digits) and cents:
            # 金额大到分位格装不下：完整金额右对齐写在格子区上，不丢数
            put(table["note_x0_mm"] - 2, y, yuan_str(cents), 10, "right")
            continue
        for cell_index, digit in enumerate(digits):
            if digit:
                x = table["digit_x0_mm"] + (cell_index + 0.5) * table["digit_cell_width_mm"]
                put(x, y, digit, 11, "center")
    refund = data.get("refund_cents", 0)
    values = {
        "upper_amount": to_chinese_upper(data.get("grand_total_cents", 0)),
        "grand_str": yuan_str(data.get("grand_total_cents", 0)),
        "loan_str": yuan_str(data.get("loan_cents", 0)),
        # refund = 报销 - 借款：正数应补、负数应退、零不退不补，见 refund_str
        "refund_str": refund_str(refund),
        "invoice_count_str": f"{data.get('invoice_count', 0)} 张",
    }
    for key, _label, _label_x, y, value_x in template["footer_fields"]:
        put(value_x, y, values.get(key, ""), 10)
