"""Create and enqueue a Job de Analiză, cancelling stale jobs on the branch (D-003)."""
import logging
from typing import Optional

from sqlalchemy.orm import Session

from app.analyzer.docker import kill_container_if_active
from app.models.analysis import AnalysisJob
from app.models.repository import Repository
from app.worker.queue import enqueue_analysis_job
from app.worker.redis import mark_job_cancelled

logger = logging.getLogger(__name__)


def queue_analysis(
    db: Session,
    repo: Repository,
    commit_sha: str,
    branch: str,
    triggered_by: str,
    pr_number: Optional[int] = None,
    delivery_id: Optional[str] = None,
) -> AnalysisJob:
    active_jobs = db.query(AnalysisJob).filter(
        AnalysisJob.repository_id == repo.id,
        AnalysisJob.branch == branch,
        AnalysisJob.status.in_(["QUEUED", "RUNNING"]),
    ).all()

    for old_job in active_jobs:
        old_job.status = "CANCELLED"
        mark_job_cancelled(old_job.id)
        if old_job.container_id:
            kill_container_if_active(old_job.container_id)
        logger.info("Cancelled obsolete job %d on branch %s", old_job.id, branch)

    new_job = AnalysisJob(
        repository_id=repo.id,
        commit_sha=commit_sha,
        branch=branch,
        pr_number=pr_number,
        delivery_id=delivery_id,
        status="QUEUED",
        triggered_by=triggered_by,
    )
    db.add(new_job)
    db.commit()
    db.refresh(new_job)

    enqueue_analysis_job(
        job_id=new_job.id,
        repository_id=repo.id,
        commit_sha=commit_sha,
        branch=branch,
        delivery_id=delivery_id,
    )
    return new_job
