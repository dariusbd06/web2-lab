"""RQ worker entrypoint: python3 -m app.worker.runner"""
import logging
import sys

import redis
from rq import Worker

from app.config import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("worker.runner")

LISTEN_QUEUES = ["analysis"]


def main() -> None:
    # RQ stores pickled job data, so its connection must not decode responses
    redis_conn = redis.from_url(get_settings().REDIS_URL)
    redis_conn.ping()

    logger.info("Starting RQ worker listening on queues: %s", LISTEN_QUEUES)
    worker = Worker(LISTEN_QUEUES, connection=redis_conn)
    # The scheduler moves delayed retries (TRANSIENT_RETRY_POLICY) back onto the queue
    worker.work(with_scheduler=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.info("Worker stopped by user.")
        sys.exit(0)
