"""Developer dashboard (/dashboard) and admin view (/admin)."""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.session import create_session
from app.models.analysis import AnalysisFinding, AnalysisJob
from app.models.repository import Repository
from app.models.user import User
from app.worker.redis import get_redis_client, is_job_cancelled


def login(client: TestClient, user: User) -> None:
    client.cookies.set("web2lab_session", create_session(user_id=user.id, role=user.role))


@pytest.fixture
def dev(db_session: Session) -> Dict[str, Any]:
    user = User(github_id=7401, username="dash-dev")
    other = User(github_id=7402, username="someone-else")
    db_session.add_all([user, other])
    db_session.commit()
    repo = Repository(github_repo_id=74010, name="app", full_name="dash-dev/app",
                      owner_id=user.id, clone_url="https://github.com/dash-dev/app.git")
    foreign = Repository(github_repo_id=74020, name="theirs", full_name="someone-else/theirs",
                         owner_id=other.id, clone_url="https://github.com/someone-else/theirs.git")
    db_session.add_all([repo, foreign])
    db_session.commit()
    base = datetime(2026, 11, 20, tzinfo=timezone.utc)
    jobs = []
    for i, (score, cc) in enumerate([(70.0, 4.0), (82.5, 3.2)]):
        job = AnalysisJob(
            repository_id=repo.id, commit_sha=f"{i + 1}" * 40, branch="main", status="COMPLETED",
            score=score, completed_at=base + timedelta(days=i),
            metrics={"tests": {"passed": 3 + i, "failed": 0, "total": 3 + i},
                     "complexity": {"avg": cc, "max": 9}, "lint_count": 2 - i,
                     "comparison": {"has_previous": i > 0, "score_delta": 12.5 if i else 0.0}},
        )
        db_session.add(job)
        jobs.append(job)
    db_session.commit()
    db_session.add(AnalysisFinding(job_id=jobs[1].id, tool_name="ruff", category="lint",
                                   severity="warning", file_path="src/main.py", line_number=3,
                                   rule_id="F401", message="unused import"))
    db_session.commit()
    return {"user": user, "other": other, "repo": repo, "foreign": foreign, "jobs": jobs}


def test_dashboard_requires_login(client: TestClient) -> None:
    resp = client.get("/dashboard", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/auth/github/login"


def test_dashboard_lists_own_repositories_with_toggles(
    client: TestClient, dev: Dict[str, Any]
) -> None:
    login(client, dev["user"])
    resp = client.get("/dashboard")
    assert resp.status_code == 200
    html = resp.text
    assert "dash-dev/app" in html
    assert "someone-else/theirs" not in html
    for field in ("enabled_lint", "enabled_tests", "enabled_complexity", "enabled_audit",
                  "enabled_secrets", "enabled_pr_comments", "is_public_portfolio"):
        assert f"/dashboard/repos/{dev['repo'].id}/toggle/{field}" in html
    assert "/dashboard/portfolio-visibility" in html
    assert "82.5" in html  # latest score


def test_toggle_check_flips_flag_and_returns_partial(
    client: TestClient, db_session: Session, dev: Dict[str, Any]
) -> None:
    login(client, dev["user"])
    rid = dev["repo"].id
    resp = client.post(f"/dashboard/repos/{rid}/toggle/enabled_lint")
    assert resp.status_code == 200
    assert "<html" not in resp.text  # HTMX partial
    assert 'aria-checked="false"' in resp.text
    db_session.expire_all()
    assert db_session.get(Repository, rid).enabled_lint is False  # type: ignore[union-attr]

    client.post(f"/dashboard/repos/{rid}/toggle/enabled_lint")
    db_session.expire_all()
    assert db_session.get(Repository, rid).enabled_lint is True  # type: ignore[union-attr]


def test_toggle_rejects_unknown_field_and_foreign_repo(
    client: TestClient, dev: Dict[str, Any]
) -> None:
    login(client, dev["user"])
    assert client.post(f"/dashboard/repos/{dev['repo'].id}/toggle/owner_id").status_code == 404
    assert client.post(
        f"/dashboard/repos/{dev['foreign'].id}/toggle/enabled_lint"
    ).status_code == 403


def test_portfolio_visibility_toggle(
    client: TestClient, db_session: Session, dev: Dict[str, Any]
) -> None:
    login(client, dev["user"])
    assert client.get("/u/dash-dev").status_code == 200
    resp = client.post("/dashboard/portfolio-visibility")
    assert resp.status_code == 200
    db_session.expire_all()
    assert db_session.get(User, dev["user"].id).portfolio_public is False  # type: ignore[union-attr]
    assert client.get("/u/dash-dev").status_code == 404


def test_repo_detail_shows_history_deltas_and_chart_data(
    client: TestClient, dev: Dict[str, Any]
) -> None:
    login(client, dev["user"])
    resp = client.get(f"/dashboard/repos/{dev['repo'].id}")
    assert resp.status_code == 200
    html = resp.text
    assert "1111111" in html and "2222222" in html  # short SHAs in history
    assert "+12.5" in html  # commit-to-commit delta
    assert 'id="trend-chart"' in html
    assert "chart.js" in html.lower()
    assert '"score": 82.5' in html  # timeline JSON for Chart.js
    assert '"avg_complexity": 3.2' in html
    assert '"tests_total": 4' in html


def test_repo_detail_of_other_users_repo_forbidden(
    client: TestClient, dev: Dict[str, Any]
) -> None:
    login(client, dev["user"])
    assert client.get(f"/dashboard/repos/{dev['foreign'].id}").status_code == 403


def test_job_detail_lists_findings(client: TestClient, dev: Dict[str, Any]) -> None:
    login(client, dev["user"])
    resp = client.get(f"/dashboard/jobs/{dev['jobs'][1].id}")
    assert resp.status_code == 200
    assert "src/main.py" in resp.text and "F401" in resp.text


def test_trigger_analysis_queues_job_for_latest_commit(
    client: TestClient, db_session: Session, dev: Dict[str, Any]
) -> None:
    login(client, dev["user"])
    rid = dev["repo"].id
    # A stale QUEUED job on the same branch is cancelled (D-003)
    stale = AnalysisJob(repository_id=rid, commit_sha="9" * 40, branch="main", status="QUEUED")
    db_session.add(stale)
    db_session.commit()

    resp = client.post(f"/dashboard/repos/{rid}/analyze", follow_redirects=False)

    assert resp.status_code == 303
    db_session.expire_all()
    queued = (db_session.query(AnalysisJob)
              .filter(AnalysisJob.repository_id == rid, AnalysisJob.status == "QUEUED").all())
    assert len(queued) == 1
    assert queued[0].commit_sha == "2" * 40
    assert queued[0].triggered_by == "manual"
    assert db_session.get(AnalysisJob, stale.id).status == "CANCELLED"  # type: ignore[union-attr]
    assert is_job_cancelled(stale.id)
    assert get_redis_client().get(f"enqueued_job:{queued[0].id}") is not None


def test_trigger_analysis_without_known_commit_is_rejected(
    client: TestClient, db_session: Session, dev: Dict[str, Any]
) -> None:
    login(client, dev["user"])
    empty = Repository(github_repo_id=74030, name="empty", full_name="dash-dev/empty",
                       owner_id=dev["user"].id, clone_url="x")
    db_session.add(empty)
    db_session.commit()
    assert client.post(f"/dashboard/repos/{empty.id}/analyze").status_code == 409


# ---------------------------------------------------------------- admin

@pytest.fixture
def admin(db_session: Session) -> User:
    user = User(github_id=7499, username="the-admin", role="admin")
    db_session.add(user)
    db_session.commit()
    return user


def test_admin_lists_users_and_active_and_stuck_jobs(
    client: TestClient, db_session: Session, admin: User, dev: Dict[str, Any]
) -> None:
    now = datetime.now(timezone.utc)
    running = AnalysisJob(repository_id=dev["repo"].id, commit_sha="a" * 40, branch="f1",
                          status="RUNNING", started_at=now - timedelta(seconds=30))
    stuck = AnalysisJob(repository_id=dev["repo"].id, commit_sha="b" * 40, branch="f2",
                        status="RUNNING", started_at=now - timedelta(hours=2))
    db_session.add_all([running, stuck])
    db_session.commit()
    login(client, admin)

    resp = client.get("/admin")

    assert resp.status_code == 200
    html = resp.text
    assert "dash-dev" in html and "someone-else" in html
    assert f'data-job-id="{running.id}" data-stuck="false"' in html
    assert f'data-job-id="{stuck.id}" data-stuck="true"' in html


def test_admin_changes_role(
    client: TestClient, db_session: Session, admin: User, dev: Dict[str, Any]
) -> None:
    login(client, admin)
    uid = dev["user"].id
    resp = client.post(f"/admin/users/{uid}/role", data={"role": "profesor"})
    assert resp.status_code == 200
    db_session.expire_all()
    assert db_session.get(User, uid).role == "profesor"  # type: ignore[union-attr]

    assert client.post(f"/admin/users/{uid}/role", data={"role": "root"}).status_code == 422


def test_profesor_blocked_from_admin(client: TestClient, db_session: Session) -> None:
    prof = User(github_id=7488, username="prof-x", role="profesor")
    db_session.add(prof)
    db_session.commit()
    login(client, prof)
    assert client.get("/admin").status_code == 403
    assert client.post(f"/admin/users/{prof.id}/role", data={"role": "admin"}).status_code == 403


def test_dashboard_score_comes_from_latest_completed_job_while_one_runs(
    client: TestClient, db_session: Session, dev: Dict[str, Any]
) -> None:
    db_session.add(AnalysisJob(repository_id=dev["repo"].id, commit_sha="7" * 40,
                               branch="main", status="RUNNING",
                               started_at=datetime.now(timezone.utc)))
    db_session.commit()
    login(client, dev["user"])
    html = client.get("/dashboard").text
    assert "RUNNING" in html  # the latest job's status is shown
    assert "82.5" in html  # and the score still comes from the latest completed job


def test_admin_cannot_demote_self(
    client: TestClient, db_session: Session, admin: User
) -> None:
    login(client, admin)
    for role in ("developer", "profesor"):
        resp = client.post(f"/admin/users/{admin.id}/role", data={"role": role})
        assert resp.status_code == 400
        assert "cannot remove your own admin role" in resp.text
    db_session.expire_all()
    assert db_session.get(User, admin.id).role == "admin"  # type: ignore[union-attr]
    # Re-saving their own admin role is harmless
    assert client.post(f"/admin/users/{admin.id}/role", data={"role": "admin"}).status_code == 200
