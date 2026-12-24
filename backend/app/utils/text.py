"""文字处理的小工具。"""


def escape_like(text: str) -> str:
    """把 LIKE 模式里的通配符当普通字符：搜“100%”“a_b”不会变成“任意字符”。配合 escape="\\" 使用。"""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
