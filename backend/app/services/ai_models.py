"""AI 通道配置的增删改查和挑选。接口层只做转发，密钥加密和审计都在这里。

主通道至多一个：把某个通道设为 is_primary 时，其余通道的 is_primary 一并清掉。
识别时挑通道的顺序：启用的 vision 通道里，主通道优先，其次 priority 小的。
"""

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai import crypto
from app.ai.crypto import AiCryptoError
from app.audit import audit
from app.core.errors import AppError, not_found
from app.models import AiModelConfig, AiUsageLog
from app.schemas.admin_extra import AiModelCreate, AiModelPublic, AiModelUpdate

# 审计 detail 里能记的字段（密钥的明文密文都不记，只记“改没改”）
_AUDIT_FIELDS = ("name", "provider", "model", "capability", "base_url", "is_primary", "priority", "enabled")


def to_public(config: AiModelConfig) -> AiModelPublic:
    """响应结构：只有末四位，没有密钥明文/密文。主密钥缺失或解密失败时末四位为 null。"""
    return AiModelPublic.model_validate(config).model_copy(
        update={"api_key_last4": crypto.api_key_last4(config.api_key_enc, config.api_key_nonce)}
    )


def list_models(db: Session) -> list[AiModelConfig]:
    stmt = select(AiModelConfig).order_by(AiModelConfig.is_primary.desc(), AiModelConfig.priority, AiModelConfig.id)
    return list(db.scalars(stmt))


def get_model(db: Session, model_id: int) -> AiModelConfig:
    config = db.get(AiModelConfig, model_id)
    if config is None:
        raise not_found("AI 通道")
    return config


def create_model(db: Session, body: AiModelCreate, actor_id: int, ip: str | None = None) -> AiModelConfig:
    config = AiModelConfig(
        name=body.name.strip(),
        provider=body.provider.strip(),
        model=body.model.strip(),
        capability=body.capability,
        base_url=body.base_url,
        is_primary=body.is_primary,
        priority=body.priority,
        enabled=body.enabled,
    )
    config.api_key_enc, config.api_key_nonce = _encrypt(body.api_key)
    db.add(config)
    db.flush()
    if config.is_primary:
        _clear_other_primary(db, config.id)
    audit(db, actor_id, "ai_model.create", "ai_model", config.id, _detail(config), ip)
    db.commit()
    return config


def update_model(
    db: Session, model_id: int, body: AiModelUpdate, actor_id: int, ip: str | None = None
) -> AiModelConfig:
    config = get_model(db, model_id)
    changes = body.model_dump(exclude_unset=True)
    api_key = changes.pop("api_key", None)
    before = {key: getattr(config, key) for key in changes}
    for key, value in changes.items():
        if value is not None:
            setattr(config, key, value.strip() if isinstance(value, str) else value)
    if api_key:  # 不填或填空表示密钥不变
        config.api_key_enc, config.api_key_nonce = _encrypt(api_key)
    db.flush()
    if config.is_primary:
        _clear_other_primary(db, config.id)
    after = {key: getattr(config, key) for key in changes}
    audit(
        db,
        actor_id,
        "ai_model.update",
        "ai_model",
        config.id,
        {"before": before, "after": after, "api_key_changed": bool(api_key)},
        ip,
    )
    db.commit()
    return config


def delete_model(db: Session, model_id: int, actor_id: int, ip: str | None = None) -> None:
    """有用量记录的通道不能删（用量表外键无级联，删了用量就对不上账），改为停用。"""
    config = get_model(db, model_id)
    if db.scalar(select(AiUsageLog.id).where(AiUsageLog.model_config_id == model_id).limit(1)):
        raise AppError("STATE_CONFLICT", "该通道已有调用记录，不能删除；不用了请改为停用", 409)
    detail = _detail(config)
    db.delete(config)
    audit(db, actor_id, "ai_model.delete", "ai_model", model_id, detail, ip)
    db.commit()


def pick_vision_channel(db: Session) -> AiModelConfig | None:
    """识别拍照票用的通道：启用的 vision 通道，主通道优先，否则 priority 最小的。没有返回 None。"""
    stmt = (
        select(AiModelConfig)
        .where(AiModelConfig.enabled.is_(True), AiModelConfig.capability == "vision")
        .order_by(AiModelConfig.is_primary.desc(), AiModelConfig.priority, AiModelConfig.id)
        .limit(1)
    )
    return db.scalar(stmt)


def decrypt_key(config: AiModelConfig) -> str:
    """解出通道密钥明文。失败抛 AiCryptoError，调用方决定怎么报（测试接口报错、导入记失败）。"""
    return crypto.decrypt_api_key(config.api_key_enc, config.api_key_nonce)


def _encrypt(plain: str) -> tuple[str, str]:
    try:
        return crypto.encrypt_api_key(plain.strip())
    except AiCryptoError as exc:
        raise AppError("AI_NOT_CONFIGURED", str(exc), 503) from exc


def _clear_other_primary(db: Session, keep_id: int) -> None:
    db.execute(
        update(AiModelConfig)
        .where(AiModelConfig.id != keep_id, AiModelConfig.is_primary.is_(True))
        .values(is_primary=False)
    )
    db.flush()


def _detail(config: AiModelConfig) -> dict:
    return {key: getattr(config, key) for key in _AUDIT_FIELDS}
