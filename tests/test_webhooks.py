import hashlib
import hmac
import json

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.analysis import AnalysisJob
from app.models.repository import Repository
from app.models.user import User
from app.worker.redis import is_job_cancelled


def create_signature(body: bytes, secret: str) -> str:
    """Helper to generate GitHub sha256 signature."""
    sig = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={sig}"


def test_webhook_missing_or_invalid_hmac(client: TestClient):
    payload = {"repository": {"full_name": "owner/repo"}}
    body = json.dumps(payload).encode("utf-8")

    # Missing signature header -> 401
    resp_no_sig = client.post(
        "/api/webhooks/github",
        content=body,
        headers={"Content-Type": "application/json", "X-GitHub-Event": "push"},
    )
    assert resp_no_sig.status_code == 401

    # Invalid signature -> 401
    resp_bad_sig = client.post(
        "/api/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "push",
            "X-Hub-Signature-256": "sha256=invalidhex0000000000000000000000000000000000000000000",
        },
    )
    assert resp_bad_sig.status_code == 401


def test_webhook_ping_event(client: TestClient):
    secret = "test_global_secret_123"
    payload = {"hook_id": 12345, "zen": "Keep it logically awesome."}
    body = json.dumps(payload).encode("utf-8")
    sig = create_signature(body, secret)

    response = client.post(
        "/api/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "ping",
            "X-Hub-Signature-256": sig,
            "X-GitHub-Delivery": "delivery-ping-001",
        },
    )
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_webhook_idempotency_duplicate_delivery(client: TestClient, db_session: Session):
    user = User(github_id=9001, username="webhook-user", role="developer")
    db_session.add(user)
    db_session.commit()

    repo = Repository(
        github_repo_id=12345,
        name="test-repo",
        full_name="webhook-user/test-repo",
        clone_url="https://github.com/webhook-user/test-repo.git",
        owner_id=user.id,
        webhook_secret="repo_secret_abc123",
        is_active=True,
    )
    db_session.add(repo)
    db_session.commit()

    payload = {
        "repository": {"full_name": repo.full_name, "id": repo.github_repo_id},
        "ref": "refs/heads/main",
        "after": "1111222233334444555566667777888899990000",
    }
    body = json.dumps(payload).encode("utf-8")
    sig = create_signature(body, repo.webhook_secret)
    delivery_id = "unique-delivery-uuid-999"

    # First delivery -> 202 Accepted, enqueued
    resp1 = client.post(
        "/api/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "push",
            "X-Hub-Signature-256": sig,
            "X-GitHub-Delivery": delivery_id,
        },
    )
    assert resp1.status_code == 202
    assert resp1.json()["status"] == "queued"

    # Duplicate delivery with identical X-GitHub-Delivery -> 200 OK, duplicate
    resp2 = client.post(
        "/api/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "push",
            "X-Hub-Signature-256": sig,
            "X-GitHub-Delivery": delivery_id,
        },
    )
    assert resp2.status_code == 200
    assert resp2.json()["status"] == "duplicate"

    # Only 1 job created in DB
    jobs = db_session.query(AnalysisJob).filter(AnalysisJob.repository_id == repo.id).all()
    assert len(jobs) == 1


def test_stale_job_cancellation_rapid_pushes(client: TestClient, db_session: Session):
    user = User(github_id=9002, username="rapid-pusher", role="developer")
    db_session.add(user)
    db_session.commit()

    repo = Repository(
        github_repo_id=54321,
        name="rapid-repo",
        full_name="rapid-pusher/rapid-repo",
        clone_url="https://github.com/rapid-pusher/rapid-repo.git",
        owner_id=user.id,
        webhook_secret="rapid_secret_777",
        is_active=True,
    )
    db_session.add(repo)
    db_session.commit()

    shas = [
        "1" * 40,
        "2" * 40,
        "3" * 40,
    ]

    job_ids = []
    # Perform 3 rapid pushes on main branch
    for idx, sha in enumerate(shas):
        payload = {
            "repository": {"full_name": repo.full_name, "id": repo.github_repo_id},
            "ref": "refs/heads/main",
            "after": sha,
        }
        body = json.dumps(payload).encode("utf-8")
        sig = create_signature(body, repo.webhook_secret)
        resp = client.post(
            "/api/webhooks/github",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-GitHub-Event": "push",
                "X-Hub-Signature-256": sig,
                "X-GitHub-Delivery": f"rapid-delivery-{idx + 1}",
            },
        )
        assert resp.status_code == 202
        job_ids.append(resp.json()["job_id"])

    # Query all jobs
    jobs = (
        db_session.query(AnalysisJob)
        .filter(AnalysisJob.repository_id == repo.id)
        .order_by(AnalysisJob.id)
        .all()
    )
    assert len(jobs) == 3

    # Jobs 1 and 2 must be CANCELLED in DB and marked cancelled in Redis
    assert jobs[0].status == "CANCELLED"
    assert is_job_cancelled(jobs[0].id) is True

    assert jobs[1].status == "CANCELLED"
    assert is_job_cancelled(jobs[1].id) is True

    # Job 3 (latest commit) must be QUEUED
    assert jobs[2].status == "QUEUED"
    assert jobs[2].commit_sha == "3" * 40
    assert is_job_cancelled(jobs[2].id) is False
