"""OpenAI 兼容协议的最小客户端：chat completions 和连通性测试。

base_url 按服务商文档填到版本段为止，例如 https://api.openai.com/v1；
程序在后面接 /chat/completions 和 /models。填成完整的 .../chat/completions 也认。

测试注入：模块变量 TRANSPORT 是默认的 httpx transport，测试里 monkeypatch 它
（或给函数传 transport=httpx.MockTransport(...)），就不会调用真实外部服务。
"""

import time
from dataclasses import dataclass

import httpx

from app.core.config import get_settings

# 默认 transport。None 表示 httpx 自己建连接；测试注入 MockTransport 用它
TRANSPORT: httpx.BaseTransport | None = None


class AiCallError(Exception):
    """调用 AI 通道失败。message 可以直接记进用量日志和导入结果，不含密钥。

    latency_ms / input_tokens / output_tokens 是失败前已经知道的部分（多半是 0），
    调用方据此写 ai_usage_logs，成功失败都记一行。
    """

    def __init__(self, message: str, *, latency_ms: int = 0, input_tokens: int = 0, output_tokens: int = 0) -> None:
        super().__init__(message)
        self.latency_ms = latency_ms
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


@dataclass
class ChatResult:
    content: str
    input_tokens: int
    output_tokens: int
    latency_ms: int


def _endpoint(base_url: str, tail: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    return f"{base}/{tail}"


def _timeout(explicit: float | None) -> float:
    return get_settings().ai_timeout_seconds if explicit is None else explicit


def _client(timeout: float | None, transport: httpx.BaseTransport | None) -> httpx.Client:
    return httpx.Client(timeout=_timeout(timeout), transport=transport if transport is not None else TRANSPORT)


def _scrub(text: str, api_key: str) -> str:
    """错误信息里万一回显了密钥（有的网关会），抹掉再往外传。"""
    return text.replace(api_key, "***") if api_key else text


def chat_completion(
    *,
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict],
    timeout: float | None = None,
    transport: httpx.BaseTransport | None = None,
) -> ChatResult:
    """发一次 chat 请求，返回模型输出的文本和用量。失败抛 AiCallError。"""
    started = time.monotonic()
    try:
        with _client(timeout, transport) as client:
            response = client.post(
                _endpoint(base_url, "chat/completions"),
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": model, "messages": messages, "temperature": 0},
            )
    except httpx.TimeoutException as exc:
        raise AiCallError(f"AI 通道响应超时（{_timeout(timeout):.0f} 秒）", latency_ms=_elapsed(started)) from exc
    except httpx.HTTPError as exc:
        raise AiCallError(f"连接 AI 通道失败：{type(exc).__name__}", latency_ms=_elapsed(started)) from exc
    latency = _elapsed(started)
    if response.status_code >= 400:
        detail = _scrub(response.text.strip()[:200], api_key)
        raise AiCallError(
            f"AI 通道返回 HTTP {response.status_code}" + (f"：{detail}" if detail else ""),
            latency_ms=latency,
        )
    try:
        payload = response.json()
        message = payload["choices"][0]["message"]
        content = message["content"]
        if isinstance(content, list):  # 有的服务商把 content 拆成多段
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        if not isinstance(content, str) or not content.strip():
            raise ValueError("content 为空")
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise AiCallError("AI 通道返回的内容无法解析", latency_ms=latency) from exc
    usage = payload.get("usage") or {}
    return ChatResult(
        content=content,
        input_tokens=_token_count(usage, "prompt_tokens", "input_tokens"),
        output_tokens=_token_count(usage, "completion_tokens", "output_tokens"),
        latency_ms=latency,
    )


def test_connection(
    *,
    base_url: str,
    api_key: str,
    model: str,
    timeout: float | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict:
    """连通性测试：先 GET /models；服务商不支持这个接口（404/405）时改发一条最小 chat。

    返回 {ok, latency_ms, error, model}，不抛异常，也不记用量（用量表只记识别/分类）。
    """
    started = time.monotonic()
    try:
        with _client(timeout, transport) as client:
            response = client.get(_endpoint(base_url, "models"), headers={"Authorization": f"Bearer {api_key}"})
    except httpx.TimeoutException:
        return _test_result(False, started, f"连接超时（{_timeout(timeout):.0f} 秒）", model)
    except httpx.HTTPError as exc:
        return _test_result(False, started, f"连接失败：{type(exc).__name__}", model)
    if response.status_code in (404, 405):
        # 没有 /models 接口的网关，用一条最小 chat 探活
        try:
            result = chat_completion(
                base_url=base_url,
                api_key=api_key,
                model=model,
                messages=[{"role": "user", "content": "ping"}],
                timeout=timeout,
                transport=transport,
            )
        except AiCallError as exc:
            return _test_result(False, started, str(exc), model)
        return {"ok": True, "latency_ms": result.latency_ms, "error": None, "model": model}
    if response.status_code >= 400:
        detail = _scrub(response.text.strip()[:200], api_key)
        error = f"HTTP {response.status_code}" + (f"：{detail}" if detail else "")
        return _test_result(False, started, error, model)
    return _test_result(True, started, None, model)


def _test_result(ok: bool, started: float, error: str | None, model: str) -> dict:
    return {"ok": ok, "latency_ms": _elapsed(started), "error": error, "model": model}


def _elapsed(started: float) -> int:
    return max(int((time.monotonic() - started) * 1000), 0)


def _token_count(usage: dict, *keys: str) -> int:
    for key in keys:
        value = usage.get(key)
        if isinstance(value, int) and value >= 0:
            return value
    return 0
