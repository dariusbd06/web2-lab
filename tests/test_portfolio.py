"""D-009 public portfolio /u/{username}; D-006 commits per week (never lines of code)."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.analysis import AnalysisJob
from app.models.commit_event import CommitEvent
from app.models.repository import Repository
from app.models.user import User
from app.services.activity import weekly_commit_counts

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)  # a Tuesday


@pytest.fixture
def dev(db_session: Session) -> User:
    user = User(github_id=7201, username="folio-dev", avatar_url="https://example.test/a.png")
    db_session.add(user)
    db_session.commit()
    for i, (name, public) in enumerate([("open-proj", True), ("secret-proj", False)]):
        repo = Repository(
            github_repo_id=72010 + i,
            name=name,
            full_name=f"folio-dev/{name}",
            owner_id=user.id,
            clone_url=f"https://github.com/folio-dev/{name}.git",
            is_public_portfolio=public,
        )
        db_session.add(repo)
        db_session.commit()
        db_session.add(AnalysisJob(
            repository_id=repo.id, commit_sha=f"{i}" * 40, branch="main", status="COMPLETED",
            score=88.0, completed_at=NOW,
            metrics={"languages": ["python", "javascript"] if public else ["php"],
                     "diff": {"lines_added": 48213, "lines_removed": 5}},
        ))
        for d in range(3):
            db_session.add(CommitEvent(
                repository_id=repo.id, commit_sha=f"{name[:4]}{d}".ljust(40, "0"),
                committed_at=NOW - timedelta(days=d * 7),
            ))
        db_session.commit()
    return user


def test_portfolio_renders_public_projects_stack_badges_and_commit_activity(
    client: TestClient, dev: User
) -> None:
    resp = client.get("/u/folio-dev")

    assert resp.status_code == 200
    html = resp.text
    assert "folio-dev" in html
    assert "open-proj" in html
    assert "secret-proj" not in html  # is_public_portfolio=False
    assert "python" in html and "javascript" in html
    assert "php" not in html  # stack only from public projects
    assert "/api/badges/folio-dev/open-proj/quality.svg" in html
    assert "Commits per week" in html
    assert "lines of code" not in html.lower()
    assert "48213" not in html  # diff line counts never shown


def test_portfolio_disabled_returns_404(client: TestClient, db_session: Session, dev: User) -> None:
    dev.portfolio_public = False
    db_session.commit()
    assert client.get("/u/folio-dev").status_code == 404


def test_unknown_user_returns_404(client: TestClient) -> None:
    assert client.get("/u/nobody-here").status_code == 404


def test_weekly_commit_counts_buckets_by_week(db_session: Session, dev: User) -> None:
    public_ids = [r.id for r in dev.repositories if r.is_public_portfolio]

    weeks = weekly_commit_counts(db_session, public_ids, weeks=4, now=NOW)

    assert len(weeks) == 4
    assert [w["commits"] for w in weeks] == [0, 1, 1, 1]
    assert weeks[-1]["week_start"] == "2026-11-30"  # Monday of NOW's week


def test_new_users_and_repos_default_public(db_session: Session) -> None:
    user = User(github_id=7299, username="fresh")
    db_session.add(user)
    db_session.commit()
    repo = Repository(github_repo_id=72999, name="r", full_name="fresh/r", owner_id=user.id,
                      clone_url="x")
    db_session.add(repo)
    db_session.commit()
    assert user.portfolio_public is True
    assert repo.is_public_portfolio is True
