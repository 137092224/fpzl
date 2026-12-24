"""套打单据的版式坐标，全部用毫米、原点在左上角。

拿到真实单据扫描件后，量出格子位置改这里的数字即可，不用动绘制代码
（docs/04 第 5.5 节）。白纸模式按这套坐标画完整表单，套打模式只画数据，
所以标签位置和数据位置必须成对维护。
"""

# 金额分位格，从左到右：拾万 万 仟 佰 拾 元 角 分
DIGIT_LABELS = ("拾万", "万", "仟", "佰", "拾", "元", "角", "分")
# 每一格对应的分值：拾万位是 100000 元 = 10000000 分，依此类推
DIGIT_PLACES_CENTS = (10_000_000, 1_000_000, 100_000, 10_000, 1_000, 100, 10, 1)

SIMAA = {
    "page_width_mm": 210,
    "page_height_mm": 110,
    "title": "费 用 报 销 单",
    "title_y_mm": 13,
    "title_fontsize": 16,
    # 表头字段：(数据键, 标签, 标签 x, 数据 x, 数据对齐)；y 在 header_y_mm
    "header_y_mm": 21,
    "header_fields": (
        ("user_name", "报销人：", 12, 30, "left"),
        ("department", "部门：", 72, 86, "left"),
        ("job_title", "职别：", 122, 136, "left"),
        ("date_str", "日期：", 162, 176, "left"),
    ),
    "trip_fields": (),
    "trip_y_mm": None,
    # 金额表：项目列 | 分位格 | 备注列
    "table": {
        "x0_mm": 10,
        "x1_mm": 200,
        "header_y_mm": 26,
        "header_height_mm": 7,
        "row_height_mm": 7.5,
        "label_x1_mm": 55,
        "digit_x0_mm": 55,
        "digit_cell_width_mm": 10,
        "note_x0_mm": 135,
    },
    "row_labels": ("餐饮", "住宿", "加油", "交通", "其他"),
    # 表尾字段：(数据键, 标签, 标签 x, y, 数据 x)；refund 的数据自带“应退/应补”字样
    "footer_fields": (
        ("upper_amount", "合计大写：", 10, 77, 32),
        ("grand_str", "合计：", 140, 77, 154),
        ("loan_str", "原借款：", 10, 85, 32),
        ("refund_str", "应退（补）款：", 72, 85, 98),
        ("invoice_count_str", "附单据：", 140, 85, 158),
    ),
    "signature_y_mm": 97,
    "signatures": (("报销人：", 10), ("部门负责人：", 60), ("财务审核：", 118), ("出纳：", 168)),
}

KINGDEE = {
    "page_width_mm": 240,
    "page_height_mm": 120,
    "title": "差 旅 费 报 销 单",
    "title_y_mm": 13,
    "title_fontsize": 16,
    "header_y_mm": 20,
    "header_fields": (
        ("user_name", "出差人：", 12, 30, "left"),
        ("department", "部门：", 76, 90, "left"),
        ("job_title", "职别：", 130, 144, "left"),
        ("date_str", "日期：", 182, 196, "left"),
    ),
    # 差旅信息行：起讫地点、事由、起止日期和天数
    "trip_y_mm": 27,
    "trip_fields": (
        ("trip_route", "起讫地点：", 12, 34, "left"),
        ("trip_purpose", "事由：", 100, 114, "left"),
        ("trip_period", "出差日期：", 166, 186, "left"),
    ),
    "table": {
        "x0_mm": 10,
        "x1_mm": 230,
        "header_y_mm": 33,
        "header_height_mm": 7,
        "row_height_mm": 7.5,
        "label_x1_mm": 65,
        "digit_x0_mm": 65,
        "digit_cell_width_mm": 10,
        "note_x0_mm": 145,
    },
    # 车船费与市内交通费按票种分列；伙食补助是餐补部分，其余餐饮发票金额进其他
    "row_labels": ("车船费", "市内交通费", "住宿费", "伙食补助", "其他费用"),
    "footer_fields": (
        ("upper_amount", "合计大写：", 10, 84, 32),
        ("grand_str", "合计：", 168, 84, 182),
        ("loan_str", "原借款：", 10, 92, 32),
        ("refund_str", "应退（补）款：", 84, 92, 110),
        ("invoice_count_str", "附单据：", 168, 92, 186),
    ),
    "signature_y_mm": 105,
    "signatures": (("报销人：", 10), ("部门负责人：", 70), ("财务审核：", 138), ("出纳：", 196)),
}

TEMPLATES = {"simaa": SIMAA, "kingdee": KINGDEE}
