import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

import redis

from app.config import get_settings

logger = logging.getLogger(__name__)


class InMemoryRedis:
    """In-memory Redis implementation for testing and fallback environments."""

    def __init__(self) -> None:
        self._store: Dict[str, Tuple[Any, Optional[datetime]]] = {}

    def _is_expired(self, key: str) -> bool:
        if key not in self._store:
            return True
        val, expiry = self._store[key]
        if expiry and datetime.now(timezone.utc) > expiry:
            del self._store[key]
            return True
        return False

    def ping(self) -> bool:
        return True

    def get(self, name: str) -> Optional[str]:
        if self._is_expired(name):
            return None
        val, _ = self._store[name]
        return str(val) if val is not None else None

    def set(
        self,
        name: str,
        value: Any,
        ex: Optional[int] = None,
        nx: bool = False,
    ) -> bool:
        if nx and not self._is_expired(name):
            return False
        expiry = datetime.now(timezone.utc) + timedelta(seconds=ex) if ex else None
        self._store[name] = (value, expiry)
        return True

    def delete(self, *names: str) -> int:
        count = 0
        for name in names:
            if name in self._store:
                del self._store[name]
                count += 1
        return count

    def exists(self, *names: str) -> int:
        count = 0
        for name in names:
            if not self._is_expired(name):
                count += 1
        return count

    def flushall(self) -> bool:
        self._store.clear()
        return True


_redis_instance: Optional[Any] = None


def get_redis_client() -> Any:
    """Get active Redis client or in-memory fallback in testing environment."""
    global _redis_instance
    if _redis_instance is not None:
        return _redis_instance

    settings = get_settings()
    if settings.APP_ENV == "testing":
        _redis_instance = InMemoryRedis()
        return _redis_instance

    try:
        client = redis.from_url(settings.REDIS_URL, decode_responses=True)
        client.ping()
        _redis_instance = client
        return _redis_instance
    except Exception as exc:
        logger.warning(
            "Could not connect to Redis at %s (%s). Falling back to InMemoryRedis.",
            settings.REDIS_URL,
            exc,
        )
        _redis_instance = InMemoryRedis()
        return _redis_instance


def reset_redis_client() -> None:
    """Reset the singleton instance (useful in tests)."""
    global _redis_instance
    _redis_instance = None


def check_and_set_delivery_id(delivery_id: str, ttl: int = 86400) -> bool:
    """Check if delivery ID was already processed (C-001 idempotency).

    Returns True if delivery ID is new and recorded.
    Returns False if delivery ID was already seen (duplicate).
    """
    client = get_redis_client()
    key = f"delivery:{delivery_id}"
    return bool(client.set(key, 1, nx=True, ex=ttl))


def mark_job_cancelled(job_id: int, ttl: int = 3600) -> None:
    """Mark an analysis job as cancelled in Redis (D-003)."""
    client = get_redis_client()
    client.set(f"job:cancel:{job_id}", 1, ex=ttl)


def is_job_cancelled(job_id: int) -> bool:
    """Check if an analysis job was cancelled."""
    client = get_redis_client()
    return bool(client.get(f"job:cancel:{job_id}"))


def record_worker_heartbeat(worker_id: str, job_id: int, ttl: int = 30) -> None:
    """Record heartbeat for active worker to detect stuck jobs."""
    client = get_redis_client()
    client.set(f"worker:heartbeat:{worker_id}", job_id, ex=ttl)


def get_worker_heartbeat(worker_id: str) -> Optional[int]:
    """Retrieve active job ID for a worker if heartbeat is alive."""
    client = get_redis_client()
    val = client.get(f"worker:heartbeat:{worker_id}")
    return int(val) if val is not None else None
