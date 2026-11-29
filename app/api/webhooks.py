import hashlib
import hmac
import json
import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.analyzer.docker import kill_container_if_active
from app.config import Settings, get_settings
from app.db.session import get_db
from app.models.analysis import AnalysisJob
from app.models.repository import Repository
from app.worker.queue import enqueue_analysis_job
from app.worker.redis import check_and_set_delivery_id, mark_job_cancelled

logger = logging.getLogger(__name__)

router = APIRouter()


def verify_hmac_signature(
    raw_body: bytes,
    signature_header: Optional[str],
    secret: str,
) -> bool:
    """Verify GitHub HMAC-SHA256 signature using constant-time comparison (D-003, C-001)."""
    if not signature_header or not signature_header.startswith("sha256="):
        return False

    expected_sig = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(signature_header, expected_sig)


@router.post("/github", summary="GitHub Webhook Ingestion API (C-001)")
async def github_webhook(
    request: Request,
    response: Response,
    x_github_delivery: Optional[str] = Header(None, alias="X-GitHub-Delivery"),
    x_github_event: Optional[str] = Header(None, alias="X-GitHub-Event"),
    x_hub_signature_256: Optional[str] = Header(None, alias="X-Hub-Signature-256"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Dict[str, Any]:
    """Ingest GitHub push and pull_request webhook events with HMAC verification and idempotency."""
    raw_body = await request.body()

    if not x_hub_signature_256:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Hub-Signature-256 header",
        )

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON payload",
        )

    # Resolve repository to retrieve its specific webhook_secret
    repo_data = payload.get("repository", {})
    repo_full_name = repo_data.get("full_name")
    repo_id_gh = repo_data.get("id")

    repo: Optional[Repository] = None
    if repo_full_name:
        repo = db.query(Repository).filter(Repository.full_name == repo_full_name).first()
    elif repo_id_gh:
        repo = db.query(Repository).filter(Repository.github_repo_id == repo_id_gh).first()

    # Determine secret to verify HMAC against (per-repo secret, or fallback to global)
    candidates_secrets = []
    if repo and repo.webhook_secret:
        candidates_secrets.append(repo.webhook_secret)
    if settings.WEBHOOK_SECRET_GLOBAL:
        candidates_secrets.append(settings.WEBHOOK_SECRET_GLOBAL)

    verified = any(
        verify_hmac_signature(raw_body, x_hub_signature_256, sec)
        for sec in candidates_secrets
    )

    if not verified:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid HMAC signature",
        )

    # Ping event response
    if x_github_event == "ping":
        return {
            "status": "ok",
            "message": "Pong! Webhook successfully received and verified.",
            "hook_id": payload.get("hook_id"),
        }

    # Idempotency check on X-GitHub-Delivery (D-003, C-001)
    if x_github_delivery:
        is_new_delivery = check_and_set_delivery_id(x_github_delivery)
        if not is_new_delivery:
            logger.info("Duplicate delivery %s ignored", x_github_delivery)
            return {
                "status": "duplicate",
                "delivery_id": x_github_delivery,
                "message": "Delivery already processed",
            }

    # Only process push and pull_request events
    if x_github_event not in ("push", "pull_request"):
        return {
            "status": "ignored",
            "event": x_github_event,
            "message": f"Event '{x_github_event}' is not monitored",
        }

    # Extract commit details
    commit_sha: Optional[str] = None
    branch: Optional[str] = None
    pr_number: Optional[int] = None

    if x_github_event == "push":
        commit_sha = payload.get("after")
        ref = payload.get("ref", "")
        # Branch deletion check
        if commit_sha == "0000000000000000000000000000000000000000" or payload.get("deleted"):
            return {"status": "ignored", "message": "Branch deletion ignored"}
        if ref.startswith("refs/heads/"):
            branch = ref[len("refs/heads/"):]
        else:
            branch = ref

    elif x_github_event == "pull_request":
        action = payload.get("action")
        if action not in ("opened", "synchronize", "reopened"):
            return {"status": "ignored", "message": f"PR action '{action}' is ignored"}
        pr_data = payload.get("pull_request", {})
        commit_sha = pr_data.get("head", {}).get("sha")
        branch = pr_data.get("head", {}).get("ref")
        pr_number = pr_data.get("number")

    if not commit_sha or not branch:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing commit sha or branch in payload",
        )

    # If repo not yet registered in web2-lab, auto-create stub repository for tracking
    if not repo:
        repo = Repository(
            github_repo_id=repo_data.get("id", 0),
            name=repo_data.get("name", "unknown"),
            full_name=repo_full_name or "unknown/unknown",
            clone_url=repo_data.get("clone_url", ""),
            default_branch=repo_data.get("default_branch", "main"),
            owner_id=1,  # fallback owner
            is_active=True,
        )
        db.add(repo)
        db.commit()
        db.refresh(repo)

    # Stale Job Cancellation (D-003):
    # Cancel previous queued or running jobs on the same repo and branch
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

    # Create new analysis job record in PostgreSQL
    new_job = AnalysisJob(
        repository_id=repo.id,
        commit_sha=commit_sha,
        branch=branch,
        pr_number=pr_number,
        delivery_id=x_github_delivery,
        status="QUEUED",
        triggered_by=x_github_event,
    )
    db.add(new_job)
    db.commit()
    db.refresh(new_job)

    # Enqueue job into RQ Queue
    enqueue_analysis_job(
        job_id=new_job.id,
        repository_id=repo.id,
        commit_sha=commit_sha,
        branch=branch,
        delivery_id=x_github_delivery,
    )

    response.status_code = status.HTTP_202_ACCEPTED
    return {
        "status": "queued",
        "delivery_id": x_github_delivery,
        "job_id": new_job.id,
        "commit_sha": commit_sha,
        "branch": branch,
    }
