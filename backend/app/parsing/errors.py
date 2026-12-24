"""文件没能读成一张发票时抛的错误。"""


class ParseError(Exception):
    """文件没能读成一张发票。"""


class NotAnInvoice(ParseError):
    """文件类型不是发票文件（扩展名或文件头不对）。"""

    def __init__(self, kind: str) -> None:
        super().__init__(f"不是发票文件（识别出的类型：{kind}）")
        self.kind = kind


class UnreadableInvoice(ParseError):
    """文件是发票文件，但程序读不出票面，需要人工填写。R17：不猜字段。"""

    def __init__(self, layout_type: str, reason: str) -> None:
        super().__init__(reason)
        self.layout_type = layout_type  # image、ofd、unknown
        self.reason = reason
