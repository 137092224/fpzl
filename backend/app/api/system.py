"""系统接口。"""

from fastapi import APIRouter
from sqlalchemy import text

from app.api.deps import DB

router = APIRouter(tags=["系统"])


@router.get("/health")
def health(db: DB) -> dict:
    """存活检查：能连上数据库才算正常。"""
    db.execute(text("SELECT 1"))
    return {"status": "ok"}
