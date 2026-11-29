from typing import Any, Dict

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.session import get_db

router = APIRouter()


@router.get("/health", summary="Health check endpoint")
def health_check(
    settings: Settings = Depends(get_settings),
) -> Dict[str, Any]:
    """Lightweight health check endpoint returning service status."""
    return {
        "status": "ok",
        "app": "web2-lab",
        "environment": settings.APP_ENV,
        "debug": settings.APP_DEBUG,
    }


@router.get("/health/db", summary="Database health check endpoint")
def health_check_db(
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Database connectivity check endpoint."""
    try:
        db.execute(text("SELECT 1"))
        db_status = "healthy"
    except Exception as exc:
        db_status = f"unhealthy: {exc}"

    return {
        "status": "ok" if db_status == "healthy" else "degraded",
        "database": db_status,
    }
