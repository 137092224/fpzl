"""数电票 XML 直读：税务数字账户导出的结构化文件，根节点是 EInvoice。

字段全靠节点名找，不依赖节点所在的层级，这样规范的版本有小出入时也能读。
安全：不解析外部实体、不联网、不加载 DTD。
"""

from pathlib import Path

from lxml import etree

from app.parsing.common import parse_date
from app.parsing.errors import UnreadableInvoice
from app.parsing.pdf_text import ITEM
from app.parsing.types import ParsedInvoice, ParsedItem
from app.utils.money import normalize_rate, to_cents, to_decimal

_PARSER = etree.XMLParser(
    resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False, remove_comments=True
)
ROOT_NAME = "EInvoice"
ITEM_CONTAINER = "IssuItemInformation"

# 开具类型：Y 蓝字发票，N 红字发票。票种：01 数电票（普通发票），02 数电票（增值税专用发票）
RED_ISSUE_CODE = "N"
SPECIAL_INVOICE_CODE = "02"
SPECIAL_VAT_CODE = "01"


def _local(element) -> str:
    return etree.QName(element).localname if isinstance(element.tag, str) else ""


def _child(element, name: str):
    return next((c for c in element if _local(c) == name), None) if element is not None else None


def _child_text(element, name: str) -> str | None:
    node = _child(element, name)
    return (node.text or "").strip() or None if node is not None else None


def _find(root, name: str):
    """按节点名找第一个，任意层级。"""
    return next((el for el in root.iter() if _local(el) == name), None)


def _find_text(root, name: str) -> str | None:
    node = _find(root, name)
    return (node.text or "").strip() or None if node is not None else None


def _label_code(root, name: str) -> str | None:
    node = _find(root, name)
    return _child_text(node, "LabelCode") if node is not None else None


def _invoice_type(root) -> str | None:
    if _label_code(root, "GeneralOrSpecialVAT") == SPECIAL_VAT_CODE:
        return "数电票专票"
    if _label_code(root, "EInvoiceType") == SPECIAL_INVOICE_CODE:
        return "数电票专票"
    if _find(root, "EInvoiceType") is not None or _find(root, "GeneralOrSpecialVAT") is not None:
        return "数电票普票"
    return None


def _is_red(root, total: int | None) -> bool:
    if _label_code(root, "InIssuType") == RED_ISSUE_CODE:
        return True
    if "红字" in (_child_text(_find(root, "InIssuType"), "LabelName") or ""):
        return True
    return total is not None and total < 0


def _item(element) -> ParsedItem:
    name = _child_text(element, "ItemName") or ""
    match = ITEM.search(name)  # 项目名称的写法和 PDF 一样：*税收分类简称*名称
    amount, tax = to_cents(_child_text(element, "Amount")), to_cents(_child_text(element, "ComTaxAm"))
    unit = _child_text(element, "Unit")
    return ParsedItem(
        name=(match.group(2).strip() if match else name.strip()),
        tax_category=match.group(1) if match else None,
        tax_code=_child_text(element, "TaxClassificationCode"),
        spec=_child_text(element, "Specification"),
        quantity=to_decimal(_child_text(element, "Quantity")),
        unit_price=to_decimal(_child_text(element, "UnPrice")),
        tax_rate=normalize_rate(_child_text(element, "TaxRate")),
        amount_cents=amount,
        tax_cents=tax,
        total_cents=amount + tax if amount is not None and tax is not None else None,
        extra={"单位": unit} if unit else {},
    )


def parse_xml(source: bytes | Path) -> ParsedInvoice:
    """读一份数电票 XML。source 是文件内容，或者磁盘上的路径（按路径解析，不把整个文件读进内存）。"""
    try:
        if isinstance(source, bytes):
            root = etree.fromstring(source, _PARSER)
        else:
            root = etree.parse(str(source), _PARSER).getroot()
    except (etree.XMLSyntaxError, OSError) as exc:
        raise UnreadableInvoice("unknown", "XML 文件格式不对，打不开") from exc
    if _local(root) != ROOT_NAME:
        raise UnreadableInvoice("unknown", "不认识的 XML 文件，需要人工填写")

    total = to_cents(_find_text(root, "TotalTax-includedAmount"))
    containers = [el for el in root.iter() if _local(el) == ITEM_CONTAINER]
    if not containers:  # 别的版本的规范可能不叫这个名字：凡是下面有 ItemName 的节点都当作一行明细
        containers = [el for el in root.iter() if _child(el, "ItemName") is not None]
    items = [item for element in containers if (item := _item(element)).amount_cents is not None]
    number = _find_text(root, "InvoiceNumber") or _find_text(root, "EIid")
    return ParsedInvoice(
        layout_type="esh_xml",
        invoice_type=_invoice_type(root),
        invoice_number=number if number and number.isdigit() else None,
        invoice_code=None,
        seller_name=_find_text(root, "SellerName"),
        seller_tax_no=_find_text(root, "SellerIdNum"),
        buyer_name=_find_text(root, "BuyerName"),
        buyer_tax_no=_find_text(root, "BuyerIdNum"),
        issue_date=parse_date(_find_text(root, "IssueTime")),
        amount_cents=to_cents(_find_text(root, "TotalAmWithoutTax")),
        tax_cents=to_cents(_find_text(root, "TotalTaxAm")),
        total_cents=total,
        total_in_words=_find_text(root, "TotalTax-includedAmountInChinese"),
        is_red=_is_red(root, total),
        items=items,
        extra={},
        page_count=None,
        page_width_mm=None,
        page_height_mm=None,
    )
