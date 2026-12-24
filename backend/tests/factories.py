"""测试用的合成票据。全是程序生成的假票，不含任何真实信息。"""

import io
import struct
import zipfile

import pymupdf

from app.parsing.common import uscc_check_digit

MM = 72 / 25.4
NUMBER = "26123456789012345678"
# 17 位 + 按国标算出来的校验位
BUYER_ID = "91310000123456789" + uscc_check_digit("91310000123456789")
SELLER_ID = "91310000987654321" + uscc_check_digit("91310000987654321")
BUYER = "测试甲有限公司"
SELLER = "测试乙有限公司"


def make_pdf(lines: list[tuple[float, float, str]]) -> bytes:
    """每次生成的字节都一样（写死创建时间、不复用文档 ID），这样“同一个文件”在测试里真的是同一个文件。"""
    doc = pymupdf.open()
    page = doc.new_page(width=210 * MM, height=140 * MM)
    for x, y, text in lines:
        page.insert_text((x, y), text, fontname="china-s", fontsize=9)
    doc.set_metadata({"creationDate": "D:20260211000000", "modDate": "D:20260211000000"})
    data = doc.tobytes(no_new_id=True)
    doc.close()
    return data


def esh_pdf(
    *,
    number: str = NUMBER,
    seller: str = SELLER,
    seller_id: str = SELLER_ID,
    buyer: str = BUYER,
    buyer_id: str = BUYER_ID,
    amount: str = "26.51",
    tax: str = "0.80",
    total: str = "27.31",
    upper: str = "贰拾柒圆叁角壹分",
    issue_date: str = "2026年02月11日",
    category: str = "运输服务",
    item_name: str = "客运服务费",
    rate: str = "3%",
    remark: str | None = None,
) -> bytes:
    """数电票版式的假票。左右两栏的购销方、明细表、合计、价税合计大写小写。

    remark 用来生成“同一张票、字节不一样”的文件（比如第二次下载的）。
    """
    lines = [
        (20, 30, "电子发票（普通发票）"),
        (20, 45, "购买方"),
        (280, 45, "销售方"),
        (20, 60, f"名称：{buyer}"),
        (280, 60, f"名称：{seller}"),
        (20, 75, "统一社会信用代码/纳税人识别号：" + buyer_id),
        (280, 75, "统一社会信用代码/纳税人识别号：" + seller_id),
        (20, 100, f"开票日期：{issue_date}"),
        (20, 115, f"发票号码：{number}"),
        (20, 135, "项目名称"),
        (200, 135, "税率"),
        (250, 135, "税额"),
        (300, 135, "金额"),
        (20, 150, f"*{category}*{item_name}"),
        (200, 150, rate),
        (250, 150, tax),
        (300, 150, amount),
        (20, 165, "合计"),
        (250, 165, f"¥{amount}"),
        (300, 165, f"¥{tax}"),
        (20, 180, f"价税合计（大写）{upper} （小写）¥{total}"),
        (20, 195, "收款人：某甲  开票人：某乙"),
    ]
    if remark:
        lines.append((300, 195, f"备注：{remark}"))
    return make_pdf(lines)


def einvoice_xml(*, number: str = NUMBER, red: bool = False, issue_time: str = "2026-08-30") -> bytes:
    """数电票 XML 的假票。一张餐饮票，带一行折扣。"""
    issue = "N" if red else "Y"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<EInvoice xmlns="http://example.invalid/einvoice">
  <Header><EIid>{number}</EIid><Version>0.32</Version>
    <InherentLabel>
      <InIssuType><LabelCode>{issue}</LabelCode><LabelName>{"红字发票" if red else "蓝字发票"}</LabelName></InIssuType>
      <EInvoiceType><LabelCode>02</LabelCode><LabelName>电子发票（增值税专用发票）</LabelName></EInvoiceType>
    </InherentLabel>
  </Header>
  <EInvoiceData>
    <SellerInformation><SellerName>{SELLER}</SellerName><SellerIdNum>{SELLER_ID}</SellerIdNum></SellerInformation>
    <BuyerInformation><BuyerName>{BUYER}</BuyerName><BuyerIdNum>{BUYER_ID}</BuyerIdNum></BuyerInformation>
    <BasicInformation>
      <TotalAmWithoutTax>437.93</TotalAmWithoutTax>
      <TotalTaxAm>26.27</TotalTaxAm>
      <TotalTax-includedAmount>464.20</TotalTax-includedAmount>
      <TotalTax-includedAmountInChinese>肆佰陆拾肆圆贰角</TotalTax-includedAmountInChinese>
    </BasicInformation>
    <IssuItemInformation>
      <ItemName>*生产生活服务*餐费</ItemName><Quantity>1</Quantity><UnPrice>488.68</UnPrice>
      <Amount>488.68</Amount><TaxRate>0.06</TaxRate><ComTaxAm>29.32</ComTaxAm>
      <TotaltaxIncludedAmount>518.00</TotaltaxIncludedAmount><TaxClassificationCode>3070401000000000000</TaxClassificationCode>
    </IssuItemInformation>
    <IssuItemInformation>
      <ItemName>*生产生活服务*餐费</ItemName><Amount>-50.75</Amount><TaxRate>0.06</TaxRate>
      <ComTaxAm>-3.05</ComTaxAm><TotaltaxIncludedAmount>-53.80</TotaltaxIncludedAmount>
    </IssuItemInformation>
  </EInvoiceData>
  <TaxSupervisionInfo><InvoiceNumber>{number}</InvoiceNumber><IssueTime>{issue_time}</IssueTime></TaxSupervisionInfo>
</EInvoice>
""".encode()


def photo() -> bytes:
    return b"\xff\xd8\xff\xe0\x00\x10JFIF" + bytes(range(256)) * 4


def zip_of(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def with_corrupt_member(archive: bytes, index: int = 0) -> bytes:
    """把压缩包里第 index 个文件的数据改坏：压缩数据流开头的块类型改成非法值。
    打开压缩包、看目录都正常，读到这个文件的内容时才报错。"""
    spoiled = bytearray(archive)
    with zipfile.ZipFile(io.BytesIO(archive)) as source:
        offset = source.infolist()[index].header_offset
    name_len, extra_len = struct.unpack("<HH", archive[offset + 26 : offset + 30])
    spoiled[offset + 30 + name_len + extra_len] = 0x07
    return bytes(spoiled)


def _central_directory(data: bytes) -> list[int]:
    """压缩包末尾目录里每个条目的起始位置。测试生成的压缩包没有注释，结束记录是固定的 22 字节。"""
    end = len(data) - 22
    count, start = struct.unpack("<H4xI", data[end + 10 : end + 20])
    offsets = []
    for _ in range(count):
        offsets.append(start)
        name_len, extra_len, comment_len = struct.unpack("<HHH", data[start + 28 : start + 34])
        start += 46 + name_len + extra_len + comment_len
    return offsets


def with_falsified_size(archive: bytes, index: int = 0, claimed: int = 10) -> bytes:
    """把压缩包里第 index 个文件登记的原始大小改成 claimed（真实内容不动）。
    这个值记了两处：文件自己的头部，和末尾目录里的条目。"""
    spoiled = bytearray(archive)
    claimed_size = struct.pack("<I", claimed)
    with zipfile.ZipFile(io.BytesIO(archive)) as source:
        header = source.infolist()[index].header_offset
    central = _central_directory(archive)[index]
    spoiled[header + 22 : header + 26] = claimed_size
    spoiled[central + 24 : central + 28] = claimed_size
    return bytes(spoiled)
