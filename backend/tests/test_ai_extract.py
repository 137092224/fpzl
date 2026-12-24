"""AI 识别：JSON 解析、图片预处理、接入导入流水线（mock transport，不调真实服务）。"""

import base64
import io
import json

import httpx
import pytest
from PIL import Image
from sqlalchemy import select
from starlette.datastructures import UploadFile

from app.ai import client as ai_client
from app.ai import crypto
from app.ai.extract import (
    PROMPT,
    AiExtractError,
    extract_invoice,
    fields_from_ai,
    parse_ai_json,
    prepare_image,
    scrub_id_numbers,
)
from app.core.config import get_settings
from app.models import AiModelConfig, AiUsageLog, ImportItem, Invoice
from app.services import rules
from app.services.uploads import ingest
from tests.conftest import make_user, run_worker
from tests.factories import BUYER, BUYER_ID, NUMBER, SELLER, SELLER_ID, make_pdf

MASTER = "test-master-key-0123456789"


@pytest.fixture(autouse=True)
def _master(monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_master_key", MASTER)
    yield
    ai_client.TRANSPORT = None


def ai_payload(**overrides) -> dict:
    data = {
        "invoice_type": "数电票普票",
        "invoice_number": NUMBER,
        "invoice_code": None,
        "seller_name": SELLER,
        "seller_tax_no": SELLER_ID,
        "buyer_name": BUYER,
        "buyer_tax_no": BUYER_ID,
        "issue_date": "2026-02-11",
        "amount_cents": 2651,
        "tax_cents": 80,
        "total_cents": 2731,
        "total_in_words": "贰拾柒圆叁角壹分",
        "items": [
            {"name": "客运服务费", "tax_category": "运输服务", "tax_rate": "3%", "amount_cents": 2651, "tax_cents": 80}
        ],
        "category": "交通",
        "confidence": 97,
    }
    data.update(overrides)
    return data


def jpeg_bytes(width=3000, height=1000, color=(200, 30, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, "JPEG")
    return buffer.getvalue()


def mock_ai(monkeypatch, content: str, status: int = 200, usage=None):
    """把通道换成假的：断言请求里带的是缩过的 JPEG，返回给定的模型输出。"""

    def handler(request):
        body = json.loads(request.content)
        image_url = body["messages"][0]["content"][1]["image_url"]["url"]
        assert image_url.startswith("data:image/jpeg;base64,")
        raw = base64.b64decode(image_url.split(",", 1)[1])
        with Image.open(io.BytesIO(raw)) as image:
            assert max(image.size) <= 2000
            assert not image.getexif()  # EXIF 不外发
        if status >= 400:
            return httpx.Response(status, text="server boom")
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": usage or {"prompt_tokens": 111, "completion_tokens": 22},
            },
        )

    monkeypatch.setattr(ai_client, "TRANSPORT", httpx.MockTransport(handler))


def setup_channel(db, **overrides) -> AiModelConfig:
    enc, nonce = crypto.encrypt_api_key("sk-test-1234", MASTER)
    channel = AiModelConfig(
        name="视觉通道",
        provider="example",
        model="vision-1",
        capability="vision",
        base_url="https://example.invalid/v1",
        api_key_enc=enc,
        api_key_nonce=nonce,
        is_primary=True,
        priority=0,
        enabled=True,
    )
    for key, value in overrides.items():
        setattr(channel, key, value)
    db.add(channel)
    db.commit()
    return channel


def upload_and_run(db, user, storage, data: bytes, name="photo.jpg") -> ImportItem:
    task = ingest(db, user, storage, [UploadFile(file=io.BytesIO(data), filename=name)])
    run_worker(db, storage)
    return db.scalars(select(ImportItem).where(ImportItem.task_id == task.id)).one()


# ---------------------------------------------------------------- 纯函数


def test_parse_ai_json_tolerates_fences_and_prose():
    assert parse_ai_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_ai_json('好的，结果是 {"a": 1} 以上') == {"a": 1}
    with pytest.raises(AiExtractError):
        parse_ai_json("看不清这张票")
    with pytest.raises(AiExtractError):
        parse_ai_json('{"a": }')


def test_parse_ai_json_ignores_braces_after_the_object():
    """P1-3：模型在 JSON 后附带含 "}" 的文字时，raw_decode 只取第一个完整对象，不解析失败。"""
    assert parse_ai_json('{"a": 1} 以上是结果，注意 } 不要漏了') == {"a": 1}
    assert parse_ai_json('结果：{"a": {"b": 2}} 后面还有 } 和 { 这样的符号') == {"a": {"b": 2}}
    assert parse_ai_json('{"a": "含 } 的字符串"} 尾巴 }') == {"a": "含 } 的字符串"}


def test_fields_from_ai_coerces_and_scrubs():
    fields, confidence, category = fields_from_ai(
        ai_payload(
            confidence=150,  # 超出范围要钳住
            seller_name="某公司 身份证 110101199001011234",
            extra={"id_card": "110101199001011234", "note": "证件号110101199001011234"},
        )
    )
    assert confidence == 100
    assert category == "交通"
    assert "110101199001011234" not in fields.seller_name
    assert fields.extra == {"note": "证件号***"}  # 身份证号抹掉，id_card 键整个去掉
    assert fields.seller_tax_no == SELLER_ID  # 税号不是身份证号，不抹

    _, confidence, category = fields_from_ai({"category": "不存在的类"})
    assert (confidence, category) == (0, None)  # 没给置信度按 0，分类不合法不用


def test_scrub_id_numbers_keeps_invoice_number():
    assert scrub_id_numbers({"n": NUMBER}) == {"n": NUMBER}  # 20 位票号不动
    assert scrub_id_numbers("身份证110101199001011234。") == "身份证***。"


def test_prepare_image_resizes_and_strips_exif(tmp_path):
    source = tmp_path / "big.jpg"
    image = Image.new("RGB", (4000, 1000), (10, 20, 30))
    exif = Image.Exif()
    exif[271] = "TestCamera"  # Make
    image.save(source, "JPEG", exif=exif)
    prepared = prepare_image(source, "image")
    with Image.open(io.BytesIO(prepared)) as result:
        assert result.size == (2000, 500)
        assert not result.getexif()


def test_extract_invoice_records_usage_on_bad_json(tmp_path, monkeypatch):
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(jpeg_bytes(800, 600))
    mock_ai(monkeypatch, "不是 JSON")
    with pytest.raises(AiExtractError) as caught:
        extract_invoice(
            base_url="https://example.invalid/v1",
            api_key="sk-test",
            model="vision-1",
            file_path=photo,
            kind="image",
        )
    assert caught.value.input_tokens == 111  # 调用成功了，用量要能记上


# ---------------------------------------------------------------- 接入导入


def test_photo_recognized_by_ai(db, storage, monkeypatch):
    user = make_user(db, "zhang", name="张三")
    rules.seed(db, user.id)
    setup_channel(db)
    mock_ai(monkeypatch, "```json\n" + json.dumps(ai_payload(), ensure_ascii=False) + "\n```")
    item = upload_and_run(db, user, storage, jpeg_bytes())
    assert item.result == "ok", item.message
    invoice = db.get(Invoice, item.invoice_id)
    assert (invoice.status, invoice.parse_method, invoice.ai_confidence) == ("available", "ai", 97)
    # 口径 C6：规则分类优先于 AI 分类——这里税收分类简称已命中“交通”，来源记 tax_class 而不是 ai
    assert (invoice.category, invoice.category_source) == ("交通", "tax_class")
    assert invoice.total_cents == 2731 and invoice.fingerprint == f"ELEC:{NUMBER}"
    usage = db.scalars(select(AiUsageLog)).one()
    assert (usage.ok, usage.input_tokens, usage.output_tokens, usage.invoice_id) == (
        True,
        111,
        22,
        invoice.id,
    )


def test_scan_pdf_recognized_by_ai(db, storage, monkeypatch):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    setup_channel(db)
    mock_ai(monkeypatch, json.dumps(ai_payload(), ensure_ascii=False))
    item = upload_and_run(db, user, storage, make_pdf([]), name="scan.pdf")  # 无文字层
    assert item.result == "ok", item.message
    invoice = db.get(Invoice, item.invoice_id)
    assert (invoice.layout_type, invoice.parse_method) == ("image", "ai")


def test_ai_category_is_only_a_fallback_when_no_rule_matches(db, storage, monkeypatch):
    """口径 C6：规则（税收分类/关键词）未命中时，才用合法的 AI 分类兜底，来源记 ai。"""
    user = make_user(db, "zhang", name="张三")
    rules.seed(db, user.id)
    setup_channel(db)
    payload = ai_payload(
        category="交通",
        items=[
            {
                "name": "云服务费",
                "tax_category": "信息系统增值服务",
                "tax_rate": "6%",
                "amount_cents": 2651,
                "tax_cents": 80,
            }
        ],
    )
    mock_ai(monkeypatch, json.dumps(payload, ensure_ascii=False))
    item = upload_and_run(db, user, storage, jpeg_bytes())
    assert item.result == "ok", item.message
    invoice = db.get(Invoice, item.invoice_id)
    assert (invoice.category, invoice.category_source) == ("交通", "ai")


def test_ai_red_invoice_is_not_stored(db, storage, monkeypatch):
    """口径 C6 / R15：AI 识别出的红字发票（金额或价税合计为负）不入池，用量照常记。"""
    user = make_user(db, "zhang", name="张三")
    rules.seed(db, user.id)
    setup_channel(db)
    mock_ai(
        monkeypatch,
        json.dumps(ai_payload(amount_cents=-2651, tax_cents=-80, total_cents=-2731), ensure_ascii=False),
    )
    item = upload_and_run(db, user, storage, jpeg_bytes())
    assert (item.result, item.invoice_id) == ("red_invoice", None)
    assert "红字发票不入池" in item.message
    assert db.scalar(select(Invoice.id)) is None
    usage = db.scalars(select(AiUsageLog)).one()
    assert usage.ok is True
    db.refresh(user)
    assert user.storage_used_bytes == 0


@pytest.mark.parametrize(
    "overrides",
    [
        # 模型按绝对值读数：票种写明红字，金额全是正数（QA-D1 原始复现）
        {"invoice_type": "红字数电票普票"},
        # 票种没写红字、金额为正，但大写以「负」开头
        {"total_in_words": "负贰拾柒圆叁角壹分"},
        # 金额为负但价税合计被读成正数
        {"amount_cents": -2651, "tax_cents": -80},
    ],
)
def test_ai_red_invoice_positive_amounts_still_blocked(db, storage, monkeypatch, overrides):
    """QA-D1 / C6：红字信号任一命中（票种含红字、金额/合计为负、大写以负开头）一律拦截不入池。"""
    user = make_user(db, "zhang", name="张三")
    rules.seed(db, user.id)
    setup_channel(db)
    mock_ai(monkeypatch, json.dumps(ai_payload(**overrides), ensure_ascii=False))
    item = upload_and_run(db, user, storage, jpeg_bytes())
    assert (item.result, item.invoice_id) == ("red_invoice", None)
    assert "红字发票不入池" in item.message
    assert db.scalar(select(Invoice.id)) is None
    usage = db.scalars(select(AiUsageLog)).one()
    assert usage.ok is True  # 用量照常记
    db.refresh(user)
    assert user.storage_used_bytes == 0


def test_prompt_requires_negative_amounts_for_red_invoices():
    """QA-D1：提示词必须明确要求红字金额保留负号，不能只靠 importer 兜底。"""
    assert "红字发票的金额、税额、价税合计必须保留负号" in PROMPT


def test_low_confidence_goes_to_review(db, storage, monkeypatch):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    setup_channel(db)
    mock_ai(monkeypatch, json.dumps(ai_payload(confidence=50), ensure_ascii=False))
    item = upload_and_run(db, user, storage, jpeg_bytes())
    assert item.result == "review"
    invoice = db.get(Invoice, item.invoice_id)
    assert invoice.status == "pending_review"
    assert any("置信度" in problem for problem in invoice.extra["review_problems"])
    assert invoice.ai_confidence == 50


def test_failed_checks_go_to_review(db, storage, monkeypatch):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    setup_channel(db)
    mock_ai(monkeypatch, json.dumps(ai_payload(total_cents=9999), ensure_ascii=False))
    item = upload_and_run(db, user, storage, jpeg_bytes())
    assert item.result == "review"
    invoice = db.get(Invoice, item.invoice_id)
    assert invoice.status == "pending_review"
    assert invoice.total_cents == 2731  # 库里按金额+税额存，票面原值留 extra
    assert invoice.extra["printed_total_cents"] == 9999


def test_channel_failure_is_parse_failed_not_crash(db, storage, monkeypatch):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    setup_channel(db)
    mock_ai(monkeypatch, "", status=500)
    item = upload_and_run(db, user, storage, jpeg_bytes())
    assert item.result == "parse_failed"
    assert item.message.startswith("AI识别通道不可用")
    assert item.invoice_id is None
    assert db.scalar(select(Invoice.id)) is None  # 没建发票，也没扣配额
    db.refresh(user)
    assert user.storage_used_bytes == 0
    usage = db.scalars(select(AiUsageLog)).one()
    assert usage.ok is False and "500" in usage.error


def test_no_channel_keeps_manual_entry(db, storage, monkeypatch):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    # 不配通道：保持原有行为，待复核人工填写，不记用量
    item = upload_and_run(db, user, storage, jpeg_bytes())
    assert item.result == "review"
    invoice = db.get(Invoice, item.invoice_id)
    assert invoice.parse_method == "manual" and invoice.extra["needs_manual_entry"] is True
    assert db.scalar(select(AiUsageLog.id)) is None


def test_disabled_or_text_channel_not_used(db, storage, monkeypatch):
    user = make_user(db, "zhang")
    rules.seed(db, user.id)
    setup_channel(db, enabled=False)
    setup_channel(db, capability="text", is_primary=False)
    item = upload_and_run(db, user, storage, jpeg_bytes())
    assert db.get(Invoice, item.invoice_id).parse_method == "manual"
