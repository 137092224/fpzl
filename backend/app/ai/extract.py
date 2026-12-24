"""用视觉模型抽取票面字段：图片预处理 → 提示词 → 解析 JSON → InvoiceFields。

脱敏说明（docs/07 第 4 片验收）：提示词明确要求模型不要输出身份证号等个人信息，
落库前还会把字段和 extra 里形如身份证号的内容抹掉。但图片本身仍可能含身份证号
（比如火车票、行程单上印的），发往外部接口前必须先确认服务商可接收这类图片，
或改用内网模型；这一条靠部署时确认，代码里没法替人做决定。
"""

import base64
import io
import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

import httpx
import pymupdf
from PIL import Image, ImageOps

from app.ai import client
from app.ai.client import AiCallError
from app.models.invoice import CATEGORIES
from app.parsing.common import parse_date
from app.schemas.invoice import InvoiceFields, InvoiceItemFields

MAX_EDGE = 2000  # 长边缩到这么多像素再发（docs/04 第 5.6 节）
JPEG_QUALITY = 85

# 18 位身份证号（17 位数字 + 数字或 X）和 15 位旧身份证号。只抹独立出现的一串，
# 不碰 20 位发票号码和 18 位统一社会信用代码（后者在税号字段里单独豁免）
_ID_CARD = re.compile(r"(?<!\d)(?:\d{17}[\dXx]|\d{15})(?!\d)")

PROMPT = """你是一个发票信息抽取助手。看这张发票图片，只输出一个 JSON 对象，
不要输出任何其他文字，不要用 markdown 代码块包裹。

JSON 字段如下，读不出的填 null，金额一律用整数“分”（例如 27.31 元填 2731）：
{
  "invoice_type": "票种，如 数电票普票、数电票专票、增值税电子普通发票、火车票、行程单、定额票、其他",
  "invoice_number": "发票号码（字符串）",
  "invoice_code": "发票代码，旧式发票才有，没有填 null",
  "seller_name": "销售方名称",
  "seller_tax_no": "销售方税号",
  "buyer_name": "购买方名称",
  "buyer_tax_no": "购买方税号",
  "issue_date": "开票日期，格式 YYYY-MM-DD",
  "amount_cents": 合计金额（分，整数）,
  "tax_cents": 合计税额（分，整数）,
  "total_cents": 价税合计（分，整数）,
  "total_in_words": "价税合计大写",
  "items": [{"name": "项目名称", "tax_category": "税收分类简称，没有填 null",
             "tax_rate": "税率如 3%，没有填 null", "amount_cents": 金额（分）, "tax_cents": 税额（分）}],
  "category": "费用分类，只能是 餐饮、住宿、加油、交通、其他 之一",
  "confidence": 你对这次抽取结果的置信度，0 到 100 的整数
}

要求：
1. 只抄票面上印的内容，不要推算、不要编造；看不清的字段填 null。
2. 不要输出身份证号、银行卡号、手机号等个人信息，票面上有也不要抄进 JSON。
3. 明细行逐行抄，折扣行金额为负数。
4. 红字发票的金额、税额、价税合计必须保留负号（明细行同样为负），不要按绝对值填正数；
   票种如实填，如 红字数电票普票。"""


class AiExtractError(Exception):
    """图片处理或模型输出解析失败。带上已知的用量，调用方写 ai_usage_logs 时用。"""

    def __init__(self, message: str, *, latency_ms: int = 0, input_tokens: int = 0, output_tokens: int = 0) -> None:
        super().__init__(message)
        self.latency_ms = latency_ms
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


@dataclass
class ExtractResult:
    fields: InvoiceFields
    confidence: int  # 0-100
    category: str | None  # 模型给的分类，合法才有值
    input_tokens: int
    output_tokens: int
    latency_ms: int


def extract_invoice(
    *,
    base_url: str,
    api_key: str,
    model: str,
    file_path: Path,
    kind: str,
    timeout: float | None = None,
    transport: httpx.BaseTransport | None = None,
) -> ExtractResult:
    """识别一个文件（图片或无文字层的 PDF）。失败抛 AiCallError 或 AiExtractError。"""
    try:
        jpeg = prepare_image(file_path, kind)
    except AiExtractError:
        raise
    except Exception as exc:  # 图片损坏、PDF 打不开等，都算这次识别失败，不让导入任务崩
        raise AiExtractError(f"图片无法处理：{type(exc).__name__}") from exc
    image_url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
    result = client.chat_completion(
        base_url=base_url,
        api_key=api_key,
        model=model,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROMPT},
                    {"type": "image_url", "image_url": {"url": image_url}},
                ],
            }
        ],
        timeout=timeout,
        transport=transport,
    )
    try:
        data = parse_ai_json(result.content)
        fields, confidence, category = fields_from_ai(data)
    except AiExtractError as exc:
        # 调用本身成功了，用量要记上，再把解析失败报出去
        exc.input_tokens, exc.output_tokens, exc.latency_ms = (
            result.input_tokens,
            result.output_tokens,
            result.latency_ms,
        )
        raise
    return ExtractResult(
        fields=fields,
        confidence=confidence,
        category=category,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        latency_ms=result.latency_ms,
    )


def prepare_image(file_path: Path, kind: str) -> bytes:
    """把文件变成发给模型的 JPEG：去 EXIF（顺带按方向摆正）、长边缩到 2000、转 RGB。

    PDF（无文字层的扫描件）渲染第一页。kind 是导入流水线的文件类型：image 或 pdf。
    """
    if kind == "pdf":
        raw = _render_pdf_first_page(file_path)
        image = Image.open(io.BytesIO(raw))
    elif kind == "image":
        image = Image.open(file_path)
    else:
        raise AiExtractError(f"{kind} 文件不支持 AI 识别")
    with image:
        image = ImageOps.exif_transpose(image)  # 按 EXIF 方向摆正；重新编码后 EXIF 不再带出去
        image = image.convert("RGB")
        image.thumbnail((MAX_EDGE, MAX_EDGE), Image.LANCZOS)
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=JPEG_QUALITY)  # 不传 exif，元数据不外发
        return buffer.getvalue()


def _render_pdf_first_page(file_path: Path) -> bytes:
    with pymupdf.open(filename=str(file_path), filetype="pdf") as doc:
        if doc.needs_pass:
            doc.authenticate("")  # 有的票设了空密码的使用限制
        if doc.is_encrypted or doc.page_count == 0:
            raise AiExtractError("PDF 打不开，无法渲染成图片识别")
        page = doc[0]
        longest = max(page.rect.width, page.rect.height) or 1
        zoom = min(MAX_EDGE / longest, 4.0)
        return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")


def parse_ai_json(content: str) -> dict:
    """模型输出 → dict。容错：剥 markdown 代码块、前后多余文字，只取第一个 JSON 对象。

    用 JSONDecoder.raw_decode 从首个 "{" 开始解析：模型在 JSON 后附带的文字里
    可能含有 "}"，旧的 rfind("}") 会把那些文字也吞进 JSON 导致解析失败。
    """
    text = (content or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    start = text.find("{")
    if start < 0:
        raise AiExtractError("AI 返回的内容里没有 JSON")
    try:
        data, _ = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError as exc:
        raise AiExtractError("AI 返回的 JSON 无法解析") from exc
    if not isinstance(data, dict):
        raise AiExtractError("AI 返回的不是 JSON 对象")
    return data


def fields_from_ai(data: dict) -> tuple[InvoiceFields, int, str | None]:
    """模型给的 dict → （票面字段， 置信度， 分类）。字段做类型容错和脱敏，校验交给 check_invoice。"""
    items = []
    for raw in data.get("items") or []:
        if not isinstance(raw, dict):
            continue
        name = _text(raw.get("name"), 128)
        amount, tax = _cents(raw, "amount"), _cents(raw, "tax")
        if not name or amount is None or tax is None:
            continue  # 明细不完整就丢这一行，校验时会因合计对不上转待复核
        items.append(
            InvoiceItemFields(
                name=name,
                tax_category=_text(raw.get("tax_category"), 64),
                tax_code=_text(raw.get("tax_code"), 32),
                spec=_text(raw.get("spec"), 64),
                tax_rate=_text(raw.get("tax_rate"), 16),
                amount_cents=amount,
                tax_cents=tax,
                extra=_scrub(raw.get("extra")) if isinstance(raw.get("extra"), dict) else {},
            )
        )
    fields = InvoiceFields(
        invoice_type=_text(data.get("invoice_type"), 32),
        invoice_number=_digits(data.get("invoice_number"), 32),
        invoice_code=_digits(data.get("invoice_code"), 12),
        seller_name=_text(data.get("seller_name"), 128),
        seller_tax_no=_text(data.get("seller_tax_no"), 20, keep_id_like=True),
        buyer_name=_text(data.get("buyer_name"), 128),
        buyer_tax_no=_text(data.get("buyer_tax_no"), 20, keep_id_like=True),
        issue_date=_date(data.get("issue_date")),
        amount_cents=_cents(data, "amount"),
        tax_cents=_cents(data, "tax"),
        total_cents=_cents(data, "total"),
        total_in_words=_text(data.get("total_in_words"), 64),
        items=items,
        extra=_scrub(data.get("extra")) if isinstance(data.get("extra"), dict) else {},
    )
    category = data.get("category")
    return fields, _confidence(data.get("confidence")), category if category in CATEGORIES else None


def scrub_id_numbers(value):
    """递归抹掉形如身份证号的内容。落库前对 extra 和文本字段用，税号/票号字段不经过这里。"""
    if isinstance(value, str):
        return _ID_CARD.sub("***", value)
    if isinstance(value, dict):
        return {
            key: scrub_id_numbers(item)
            for key, item in value.items()
            if "身份证" not in str(key) and "id_card" not in str(key).lower()
        }
    if isinstance(value, list):
        return [scrub_id_numbers(item) for item in value]
    return value


_scrub = scrub_id_numbers


def _text(value, limit: int, *, keep_id_like: bool = False) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in ("null", "none"):
        return None
    if not keep_id_like:
        text = _ID_CARD.sub("***", text)
    return text[:limit]


def _digits(value, limit: int) -> str | None:
    """票号/代码：模型可能给数字类型或带空格，统一成只含数字字母的字符串。"""
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = re.sub(r"[\s-]", "", str(value)).strip()
    return text[:limit] or None


def _cents(data: dict, stem: str) -> int | None:
    """取金额：优先 {stem}_cents（分）；模型误给 {stem} 或 {stem}_yuan（元）时换算成分。"""
    value = data.get(f"{stem}_cents")
    if value is not None:
        try:
            return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        except InvalidOperation:
            return None
    for key in (f"{stem}_yuan", stem):
        value = data.get(key)
        if value is not None:
            try:
                return int((Decimal(str(value)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            except InvalidOperation:
                return None
    return None


def _date(value) -> date | None:
    if isinstance(value, date):
        return value
    return parse_date(str(value)) if value else None


def _confidence(value) -> int:
    try:
        number = int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return 0  # 没给置信度就按 0 处理，必然进待复核，不猜
    return max(0, min(100, number))


__all__ = [
    "AiCallError",
    "AiExtractError",
    "ExtractResult",
    "PROMPT",
    "extract_invoice",
    "fields_from_ai",
    "parse_ai_json",
    "prepare_image",
    "scrub_id_numbers",
]
