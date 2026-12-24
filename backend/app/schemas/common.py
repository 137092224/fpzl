"""几个接口共用的结构。"""

from pydantic import BaseModel


class PageResult[T](BaseModel):
    """列表接口的统一外形。写成带类型的结构，前端才能从接口定义里生成每一行的字段。"""

    items: list[T]
    total: int
