"""C-006: cached SVG badges, ETag, invalidation on analysis completion."""
import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.worker.tasks as tasks
from app.models.analysis import AnalysisJob
from app.models.repository import Repository
from app.models.user import User
from app.services.badges import badge_cache_key, render_badge_svg
from app.worker.redis import get_redis_client


@pytest.fixture
def repo(db_session: Session) -> Repository:
    user = User(github_id=7101, username="badge-dev")
    db_session.add(user)
    db_session.commit()
    r = Repository(
        github_repo_id=71010,
        name="shiny",
        full_name="badge-dev/shiny",
        owner_id=user.id,
        clone_url="https://github.com/badge-dev/shiny.git",
    )
    db_session.add(r)
    db_session.commit()
    return r


def add_completed_job(
    db: Session,
    repo: Repository,
    score: float,
    metrics: Optional[Dict[str, Any]] = None,
    completed_at: Optional[datetime] = None,
) -> AnalysisJob:
    job = AnalysisJob(
        repository_id=repo.id,
        commit_sha="c" * 40,
        branch="main",
        status="COMPLETED",
        score=score,
        metrics=metrics or {},
        completed_at=completed_at or datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc),
    )
    db.add(job)
    db.commit()
    return job


def test_render_badge_svg_escapes_and_is_valid_svg() -> None:
    svg = render_badge_svg("quality", "<85>", "#16a34a")
    assert svg.startswith("<svg")
    assert 'xmlns="http://www.w3.org/2000/svg"' in svg
    assert "&lt;85&gt;" in svg and "<85>" not in svg
    assert "#16a34a" in svg


@pytest.mark.parametrize(
    "badge_type,metrics,score,expected_text",
    [
        ("quality", {}, 87.5, "87.5"),
        ("tests", {"tests": {"passed": 12, "failed": 1, "total": 13}}, 70.0, "12 passed, 1 failed"),
        ("vulnerabilities", {"audit": {"critical": 1, "high": 2, "medium": 0, "low": 0}}, 50.0,
         "3"),
        ("last-scan", {}, 90.0, "2026-11-30"),
    ],
)
def test_badge_types_render_svg(
    client: TestClient, db_session: Session, repo: Repository,
    badge_type: str, metrics: Dict[str, Any], score: float, expected_text: str,
) -> None:
    add_completed_job(db_session, repo, score, metrics)

    resp = client.get(f"/api/badges/badge-dev/shiny/{badge_type}.svg")

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/svg+xml")
    assert resp.headers["cache-control"] == "public, max-age=300"
    assert resp.headers["etag"].startswith('"')
    assert resp.text.startswith("<svg")
    assert expected_text in resp.text


def test_badge_without_completed_analysis_shows_no_data(
    client: TestClient, repo: Repository
) -> None:
    resp = client.get("/api/badges/badge-dev/shiny/quality.svg")
    assert resp.status_code == 200
    assert "no data" in resp.text


def test_unknown_repo_and_unknown_type_return_404_svg(client: TestClient, repo: Repository) -> None:
    for url in (
        "/api/badges/nobody/nothing/quality.svg",
        "/api/badges/badge-dev/shiny/coverage.svg",
    ):
        resp = client.get(url)
        assert resp.status_code == 404
        assert resp.headers["content-type"].startswith("image/svg+xml")
        assert "not found" in resp.text


def test_inactive_repo_returns_404(
    client: TestClient, db_session: Session, repo: Repository
) -> None:
    repo.is_active = False
    db_session.commit()
    assert client.get("/api/badges/badge-dev/shiny/quality.svg").status_code == 404


def test_etag_if_none_match_returns_304(
    client: TestClient, db_session: Session, repo: Repository
) -> None:
    add_completed_job(db_session, repo, 91.0)
    first = client.get("/api/badges/badge-dev/shiny/quality.svg")
    etag = first.headers["etag"]

    second = client.get("/api/badges/badge-dev/shiny/quality.svg", headers={"If-None-Match": etag})

    assert second.status_code == 304
    assert second.headers["etag"] == etag
    assert second.content == b""


def test_badge_is_cached_in_redis(
    client: TestClient, db_session: Session, repo: Repository
) -> None:
    add_completed_job(db_session, repo, 91.0)
    client.get("/api/badges/badge-dev/shiny/quality.svg")

    cached = get_redis_client().get(badge_cache_key("badge-dev/shiny", "quality"))
    assert cached is not None and "91.0" in cached

    # A newer job written behind the cache's back is not visible until invalidation
    add_completed_job(db_session, repo, 42.0)
    assert "91.0" in client.get("/api/badges/badge-dev/shiny/quality.svg").text


def test_cache_invalidated_when_worker_completes_analysis(
    client: TestClient, db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_completed_job(db_session, repo, 55.0)
    assert "55.0" in client.get("/api/badges/badge-dev/shiny/quality.svg").text

    # Worker run on an empty workspace: no checks fire, score 100
    monkeypatch.setattr(
        tasks, "SessionLocal",
        lambda: Session(bind=db_session.connection(), join_transaction_mode="create_savepoint"),
    )
    monkeypatch.setattr(tasks, "shallow_clone_repo", lambda **kw: os.path.isdir(kw["target_dir"]))
    job = AnalysisJob(repository_id=repo.id, commit_sha="d" * 40, branch="main", status="QUEUED")
    db_session.add(job)
    db_session.commit()

    assert tasks.run_analysis({"job_id": job.id})["status"] == "completed"

    assert get_redis_client().get(badge_cache_key("badge-dev/shiny", "quality")) is None
    db_session.expire_all()
    assert "100.0" in client.get("/api/badges/badge-dev/shiny/quality.svg").text
