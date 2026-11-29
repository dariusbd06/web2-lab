import logging
from typing import Any, Dict, Optional

from rq import Queue, Retry

from app.worker.redis import InMemoryRedis, get_redis_client

logger = logging.getLogger(__name__)


class TransientInfrastructureError(Exception):
    """Errors caused by transient infra issues (Docker blip, network timeout) eligible for retry."""
    pass


class AnalysisExecutionError(Exception):
    """Errors caused by user code / linting failures; strictly NOT eligible for retry."""
    pass


def get_rq_queue(name: str = "analysis") -> Optional[Queue]:
    """Return an RQ Queue attached to the Redis client if not in pure in-memory mode."""
    client = get_redis_client()
    if isinstance(client, InMemoryRedis):
        return None
    return Queue(name, connection=client)


# Transient retry policy: retry 3 times with backoff 10s, 30s, 60s
TRANSIENT_RETRY_POLICY = Retry(max=3, interval=[10, 30, 60])


def enqueue_analysis_job(
    job_id: int,
    repository_id: int,
    commit_sha: str,
    branch: str,
    delivery_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Enqueue analysis job into Redis RQ or track in-memory.

    Configured with retry policy exclusively for transient infra errors.
    """
    client = get_redis_client()
    queue = get_rq_queue("analysis")

    payload = {
        "job_id": job_id,
        "repository_id": repository_id,
        "commit_sha": commit_sha,
        "branch": branch,
        "delivery_id": delivery_id,
    }

    if queue is not None:
        rq_job = queue.enqueue(
            "app.worker.tasks.run_analysis",
            payload,
            job_id=f"analysis_{job_id}",
            retry=TRANSIENT_RETRY_POLICY,
        )
        return {"status": "enqueued", "rq_id": rq_job.id, "job_id": job_id}

    # In-memory tracking for test / lightweight environments
    client.set(f"enqueued_job:{job_id}", commit_sha, ex=3600)
    return {"status": "enqueued_in_memory", "rq_id": f"mock_{job_id}", "job_id": job_id}
