import hashlib
import hmac
import json
import secrets
from typing import Any, Dict, Optional

from fastapi import Response

from app.config import get_settings
from app.worker.redis import get_redis_client

SESSION_COOKIE_NAME = "web2lab_session"
SESSION_TTL_SECONDS = 7 * 86400  # 7 days


def create_session(user_id: int, role: str) -> str:
    """Create a new session token in Redis."""
    token = secrets.token_urlsafe(32)
    session_data = {
        "user_id": user_id,
        "role": role,
    }
    client = get_redis_client()
    client.set(
        f"session:{token}",
        json.dumps(session_data),
        ex=SESSION_TTL_SECONDS,
    )
    return token


def get_session(token: str) -> Optional[Dict[str, Any]]:
    """Retrieve session data from Redis given a session token."""
    client = get_redis_client()
    raw = client.get(f"session:{token}")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def destroy_session(token: str) -> None:
    """Remove session from Redis."""
    client = get_redis_client()
    client.delete(f"session:{token}")


def set_session_cookie(response: Response, token: str) -> None:
    """Set secure HTTP-only cookie on response."""
    settings = get_settings()
    is_secure = settings.APP_ENV != "development" and settings.APP_ENV != "testing"
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=is_secure,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    """Clear session cookie from response."""
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
    )


def sign_token(data: str) -> str:
    """Generate HMAC-SHA256 signature for data using secret key."""
    settings = get_settings()
    key = settings.SECRET_KEY.encode("utf-8")
    sig = hmac.new(key, data.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{data}.{sig}"
