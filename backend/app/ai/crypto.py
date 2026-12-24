"""AI 通道 API 密钥的加密存储：AES-256-GCM。

存法（ai_model_configs 表）：
  - api_key_enc：密文的 base64（GCM 的认证标签附在密文末尾，cryptography 库的默认输出）
  - api_key_nonce：12 字节随机 nonce 的十六进制，24 个字符

主密钥来自环境变量 AI_MASTER_KEY：
  - 是 base64 且解出来正好 32 字节的，直接当 AES-256 密钥用；
  - 其他任意字符串经 SHA-256 派生 32 字节。
换主密钥后旧密文解不开，管理员要在后台逐个重新填写通道密钥。

明文密钥只在调用通道的那一刻在内存里出现，绝不进接口响应、审计日志和普通日志。
"""

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings

NONCE_BYTES = 12  # GCM 推荐的 nonce 长度


class AiCryptoError(Exception):
    """主密钥没配置，或密文解不开（换了主密钥、数据损坏）。message 可以直接给管理员看。"""


def _master_key(explicit: str | None) -> str:
    return get_settings().ai_master_key if explicit is None else explicit


def derive_key(master_key: str | None = None) -> bytes:
    """主密钥字符串 → 32 字节 AES 密钥。没配置主密钥抛 AiCryptoError。"""
    master = (_master_key(master_key) or "").strip()
    if not master:
        raise AiCryptoError("服务器未配置 AI_MASTER_KEY，无法保存或解密 AI 通道密钥")
    try:
        raw = base64.b64decode(master, validate=True)
    except (ValueError, base64.binascii.Error):
        raw = b""
    if len(raw) == 32:
        return raw
    return hashlib.sha256(master.encode("utf-8")).digest()


def encrypt_api_key(plain: str, master_key: str | None = None) -> tuple[str, str]:
    """加密一条通道密钥，返回（api_key_enc, api_key_nonce），直接存表里的两列。"""
    nonce = os.urandom(NONCE_BYTES)
    ciphertext = AESGCM(derive_key(master_key)).encrypt(nonce, plain.encode("utf-8"), None)
    return base64.b64encode(ciphertext).decode("ascii"), nonce.hex()


def decrypt_api_key(api_key_enc: str, api_key_nonce: str, master_key: str | None = None) -> str:
    """解出通道密钥明文。主密钥缺失或密文对不上抛 AiCryptoError，不返回半截结果。"""
    key = derive_key(master_key)
    try:
        nonce = bytes.fromhex(api_key_nonce)
        ciphertext = base64.b64decode(api_key_enc, validate=True)
        plain = AESGCM(key).decrypt(nonce, ciphertext, None)
    except (ValueError, base64.binascii.Error, InvalidTag) as exc:
        raise AiCryptoError("AI 通道密钥解密失败：主密钥可能已更换，请在后台重新填写该通道的密钥") from exc
    return plain.decode("utf-8")


def api_key_last4(api_key_enc: str, api_key_nonce: str, master_key: str | None = None) -> str | None:
    """密钥末四位，后台列表里给管理员辨认通道用。解不开（没配主密钥等）返回 None，不抛错。"""
    try:
        plain = decrypt_api_key(api_key_enc, api_key_nonce, master_key)
    except AiCryptoError:
        return None
    return plain[-4:] if plain else None
