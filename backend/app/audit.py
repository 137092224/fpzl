"""审计日志。"""

import ipaddress

from sqlalchemy.orm import Session

from app.models import AuditLog


def audit(
    db: Session,
    actor_id: int,
    action: str,
    entity_type: str,
    entity_id: int,
    detail: dict | None = None,
    ip: str | None = None,
) -> None:
    """只往会话里加一条记录，由调用方随业务改动一起提交，保证要么都写入要么都不写。"""
    db.add(
        AuditLog(
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            detail=detail or {},
            ip=ip,
        )
    )


def client_ip(request) -> str | None:
    """取调用方 IP。拿到的不是合法地址时返回 None，免得写不进数据库的 inet 列。"""
    host = request.client.host if request.client else None
    if not host:
        return None
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return None
