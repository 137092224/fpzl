"""报销明细表 xlsx：双层表头，小计和合计是真实公式，底部四栏签字区。

金额在表里按元显示、两位小数；传进来的行金额是整数分，这里换算。
小计、合计写公式而不是写死数字，财务改了某个数会自动重算。
"""

import io
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

CATEGORIES = ("餐饮", "住宿", "加油", "交通", "其他")
ROW_FIELDS = ("meal_cents", "lodging_cents", "fuel_cents", "transport_cents", "other_cents")
# 列：A 序号 B 日期 C 项目 D-H 五类 I 小计 J 备注
FIRST_CATEGORY_COL = 4
SUBTOTAL_COL = 9
LAST_COL = 10
HEADER_ROW = 3
FIRST_DATA_ROW = 5
MONEY_FORMAT = "#,##0.00"
_THIN = Side(style="thin", color="999999")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_HEADER_FILL = PatternFill("solid", fgColor="D9E2F3")


def build_detail_xlsx(data: dict) -> bytes:
    """data: batch_no、title、user_name、generated_date、rows。
    rows 每项：expense_date、project、五类 *_cents、note。"""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "报销明细表"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    widths = (6, 12, 28, 13, 13, 13, 13, 13, 14, 24)
    for index, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(index)].width = width

    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=LAST_COL)
    title = sheet.cell(row=1, column=1, value="报销明细表")
    title.font = Font(size=16, bold=True)
    title.alignment = Alignment(horizontal="center", vertical="center")
    sheet.row_dimensions[1].height = 26

    generated = data.get("generated_date") or date.today()
    sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=LAST_COL)
    info = sheet.cell(
        row=2,
        column=1,
        value=(
            f"批次号：{data.get('batch_no', '')}    标题：{data.get('title', '')}    "
            f"报销人：{data.get('user_name', '')}    日期：{generated.isoformat()}"
        ),
    )
    info.font = Font(size=10)
    info.alignment = Alignment(vertical="center")

    _draw_header(sheet)
    rows = data.get("rows", [])
    for offset, row in enumerate(rows):
        _draw_row(sheet, FIRST_DATA_ROW + offset, offset + 1, row)
    total_row = FIRST_DATA_ROW + len(rows)
    _draw_total(sheet, total_row, len(rows))
    _draw_signatures(sheet, total_row + 2)
    sheet.freeze_panes = f"A{FIRST_DATA_ROW}"
    sheet.print_title_rows = f"{HEADER_ROW}:{HEADER_ROW + 1}"

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _draw_header(sheet) -> None:
    """双层表头：第一层 序号/日期/项目/费用明细(合并五类)/小计/备注，第二层五类名。"""
    top, bottom = HEADER_ROW, HEADER_ROW + 1
    for column, label in ((1, "序号"), (2, "日期"), (3, "项目"), (SUBTOTAL_COL, "小计"), (LAST_COL, "备注")):
        sheet.merge_cells(start_row=top, start_column=column, end_row=bottom, end_column=column)
        _header_cell(sheet, top, column, label)
    sheet.merge_cells(
        start_row=top,
        start_column=FIRST_CATEGORY_COL,
        end_row=top,
        end_column=FIRST_CATEGORY_COL + len(CATEGORIES) - 1,
    )
    _header_cell(sheet, top, FIRST_CATEGORY_COL, "费用明细")
    for index, label in enumerate(CATEGORIES):
        _header_cell(sheet, bottom, FIRST_CATEGORY_COL + index, label)
    for row in (top, bottom):
        for column in range(1, LAST_COL + 1):
            cell = sheet.cell(row=row, column=column)
            cell.border = _BORDER
            cell.fill = _HEADER_FILL
            cell.alignment = Alignment(horizontal="center", vertical="center")


def _header_cell(sheet, row: int, column: int, label: str) -> None:
    cell = sheet.cell(row=row, column=column, value=label)
    cell.font = Font(size=11, bold=True)


def _draw_row(sheet, row_no: int, seq: int, row: dict) -> None:
    expense_date = row.get("expense_date")
    values = {
        1: seq,
        2: expense_date.isoformat() if isinstance(expense_date, date) else expense_date,
        3: row.get("project", ""),
        LAST_COL: row.get("note") or None,
    }
    for column, value in values.items():
        cell = sheet.cell(row=row_no, column=column, value=value)
        cell.border = _BORDER
        if column in (1, 2):
            cell.alignment = Alignment(horizontal="center")
    for index, field_name in enumerate(ROW_FIELDS):
        cents = row.get(field_name) or 0
        cell = sheet.cell(row=row_no, column=FIRST_CATEGORY_COL + index)
        # 零金额留空，和纸质模板一样；公式 SUM 不受影响
        cell.value = round(cents / 100, 2) if cents else None
        cell.number_format = MONEY_FORMAT
        cell.border = _BORDER
    first = get_column_letter(FIRST_CATEGORY_COL)
    last = get_column_letter(FIRST_CATEGORY_COL + len(CATEGORIES) - 1)
    subtotal = sheet.cell(row=row_no, column=SUBTOTAL_COL, value=f"=SUM({first}{row_no}:{last}{row_no})")
    subtotal.number_format = MONEY_FORMAT
    subtotal.border = _BORDER


def _draw_total(sheet, total_row: int, row_count: int) -> None:
    sheet.merge_cells(start_row=total_row, start_column=1, end_row=total_row, end_column=3)
    label = sheet.cell(row=total_row, column=1, value="合计")
    label.font = Font(bold=True)
    label.alignment = Alignment(horizontal="center")
    last_data = FIRST_DATA_ROW + row_count - 1
    for column in range(FIRST_CATEGORY_COL, SUBTOTAL_COL + 1):
        letter = get_column_letter(column)
        cell = sheet.cell(row=total_row, column=column)
        # 没有数据行时公式没有范围，写 0
        cell.value = f"=SUM({letter}{FIRST_DATA_ROW}:{letter}{last_data})" if row_count else 0
        cell.number_format = MONEY_FORMAT
        cell.font = Font(bold=True)
    for column in range(1, LAST_COL + 1):
        sheet.cell(row=total_row, column=column).border = _BORDER


def _draw_signatures(sheet, row_no: int) -> None:
    labels = ("报销人：", "部门负责人：", "财务审核：", "出纳：")
    spans = ((1, 3), (4, 5), (6, 8), (9, 10))
    for label, (start, end) in zip(labels, spans, strict=True):
        sheet.merge_cells(start_row=row_no, start_column=start, end_row=row_no, end_column=end)
        cell = sheet.cell(row=row_no, column=start, value=label)
        cell.font = Font(size=11)
    sheet.row_dimensions[row_no].height = 22
