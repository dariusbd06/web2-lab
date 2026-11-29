"""Docker sandbox management helper."""
import logging
from typing import Optional

logger = logging.getLogger(__name__)


def kill_container_if_active(container_id: Optional[str]) -> bool:
    """Kill active ephemeral docker container if present (D-002, D-003)."""
    if not container_id:
        return False

    try:
        import docker  # type: ignore[import-untyped]
        client = docker.from_env()  # type: ignore[attr-defined]
        container = client.containers.get(container_id)
        container.kill()
        logger.info("Successfully killed obsolete container %s", container_id)
        return True
    except Exception as exc:
        logger.debug(
            "Container %s could not be killed (already stopped or unavailable): %s",
            container_id,
            exc,
        )
        return False
