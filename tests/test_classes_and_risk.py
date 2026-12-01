"""D-007 risk signals, D-005 RBAC on /classes and /admin, C-004 CSV/JSON export."""
import csv
import io
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.session import create_session
from app.models.analysis import AnalysisJob
from app.models.class_group import ClassGroup, ClassStudent
from app.models.commit_event import CommitEvent
from app.models.repository import Repository
from app.models.user import User
from app.services.risk import compute_repo_risk

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def make_user(db: Session, username: str, role: str = "developer", gid: int = 0) -> User:
    user = User(github_id=gid or abs(hash(username)) % 10_000_000, username=username, role=role)
    db.add(user)
    db.commit()
    return user


def login(client: TestClient, user: User) -> None:
    client.cookies.set("web2lab_session", create_session(user_id=user.id, role=user.role))


def make_repo(db: Session, owner: User, name: str) -> Repository:
    repo = Repository(
        github_repo_id=abs(hash(f"{owner.username}/{name}")) % 10_000_000,
        name=name, full_name=f"{owner.username}/{name}", owner_id=owner.id,
        clone_url=f"https://github.com/{owner.username}/{name}.git",
    )
    db.add(repo)
    db.commit()
    return repo


def complete_job(db: Session, repo: Repository, score: float = 80.0, secrets: int = 0,
                 tests_total: int = 5) -> AnalysisJob:
    job = AnalysisJob(
        repository_id=repo.id, commit_sha="e" * 40, branch="main", status="COMPLETED",
        score=score, completed_at=NOW - timedelta(days=1),
        metrics={"secrets_count": secrets,
                 "tests": {"passed": tests_total, "failed": 0, "total": tests_total}},
    )
    db.add(job)
    db.commit()
    return job


def add_commits(db: Session, repo: Repository, times: list[datetime]) -> None:
    for i, t in enumerate(times):
        db.add(CommitEvent(repository_id=repo.id, commit_sha=f"{repo.id:04d}{i:036d}",
                           committed_at=t))
    db.commit()


# ---------------------------------------------------------------- risk signals

def test_secret_signal(db_session: Session) -> None:
    repo = make_repo(db_session, make_user(db_session, "s1"), "leaky")
    complete_job(db_session, repo, secrets=2)
    risk = compute_repo_risk(db_session, repo, deadline=None, now=NOW)
    assert risk["secret_detected"] is True
    assert risk["zero_tests"] is False


def test_zero_tests_signal(db_session: Session) -> None:
    repo = make_repo(db_session, make_user(db_session, "s2"), "untested")
    complete_job(db_session, repo, tests_total=0)
    risk = compute_repo_risk(db_session, repo, deadline=None, now=NOW)
    assert risk["zero_tests"] is True
    assert risk["secret_detected"] is False


def test_no_completed_analysis_gives_no_analysis_signals(db_session: Session) -> None:
    repo = make_repo(db_session, make_user(db_session, "s3"), "fresh")
    risk = compute_repo_risk(db_session, repo, deadline=None, now=NOW)
    assert risk["secret_detected"] is False
    assert risk["zero_tests"] is False
    assert risk["latest_score"] is None


def test_cramming_relative_to_now_when_no_deadline(db_session: Session) -> None:
    repo = make_repo(db_session, make_user(db_session, "s4"), "crammed")
    # 8 of 10 commits (80%) in the last 48h
    add_commits(db_session, repo, [NOW - timedelta(hours=h) for h in (1, 2, 5, 10, 20, 30, 40, 47)]
                + [NOW - timedelta(days=10), NOW - timedelta(days=20)])
    risk = compute_repo_risk(db_session, repo, deadline=None, now=NOW)
    assert risk["cramming"] is True
    assert risk["window_share"] == pytest.approx(0.8)


def test_steady_work_is_not_cramming(db_session: Session) -> None:
    repo = make_repo(db_session, make_user(db_session, "s5"), "steady")
    # 7 of 10 commits = exactly 70% -> not "more than 70%"
    add_commits(db_session, repo, [NOW - timedelta(hours=h) for h in range(1, 8)]
                + [NOW - timedelta(days=d) for d in (5, 9, 14)])
    assert compute_repo_risk(db_session, repo, deadline=None, now=NOW)["cramming"] is False


def test_cramming_window_ends_at_class_deadline(db_session: Session) -> None:
    repo = make_repo(db_session, make_user(db_session, "s6"), "deadline")
    deadline = NOW - timedelta(days=7)
    # All but one commit in the 48h before the deadline; commits after it are ignored
    add_commits(db_session, repo,
                [deadline - timedelta(hours=h) for h in (1, 3, 6, 12, 24)]
                + [deadline - timedelta(days=6), NOW - timedelta(hours=1)])
    risk = compute_repo_risk(db_session, repo, deadline=deadline, now=NOW)
    assert risk["cramming"] is True
    assert risk["window_share"] == pytest.approx(5 / 6)
    # Relative to "now" the same history is not cramming
    assert compute_repo_risk(db_session, repo, deadline=None, now=NOW)["cramming"] is False


# ---------------------------------------------------------------- class pages & RBAC

@pytest.fixture
def klass(db_session: Session) -> Dict[str, Any]:
    prof = make_user(db_session, "prof-ana", role="profesor")
    alice = make_user(db_session, "alice")
    bob = make_user(db_session, "bob")
    group = ClassGroup(name="Web 2", teacher_id=prof.id, deadline=None)
    db_session.add(group)
    db_session.commit()
    for s in (alice, bob):
        db_session.add(ClassStudent(class_id=group.id, user_id=s.id))
    db_session.commit()
    leaky = make_repo(db_session, alice, "leaky-app")
    complete_job(db_session, leaky, score=60.0, secrets=1)
    clean = make_repo(db_session, bob, "clean-app")
    complete_job(db_session, clean, score=95.0)
    return {"prof": prof, "alice": alice, "bob": bob, "group": group}


@pytest.mark.parametrize("url", ["/classes", "/admin"])
def test_developer_blocked_from_professor_and_admin_routes(
    client: TestClient, db_session: Session, url: str
) -> None:
    login(client, make_user(db_session, "just-a-dev"))
    assert client.get(url).status_code == 403


def test_developer_blocked_from_class_detail_and_export(
    client: TestClient, db_session: Session, klass: Dict[str, Any]
) -> None:
    login(client, klass["alice"])
    gid = klass["group"].id
    assert client.get(f"/classes/{gid}").status_code == 403
    assert client.get(f"/api/classes/{gid}/export?format=csv").status_code == 403


def test_other_professor_cannot_see_class(
    client: TestClient, db_session: Session, klass: Dict[str, Any]
) -> None:
    login(client, make_user(db_session, "prof-other", role="profesor"))
    gid = klass["group"].id
    assert client.get(f"/classes/{gid}").status_code == 403
    assert client.get(f"/api/classes/{gid}/export?format=json").status_code == 403


def test_anonymous_page_redirects_to_login(client: TestClient) -> None:
    resp = client.get("/classes", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/auth/github/login"


def test_professor_sees_class_with_highlighted_risks(
    client: TestClient, klass: Dict[str, Any]
) -> None:
    login(client, klass["prof"])
    resp = client.get(f"/classes/{klass['group'].id}")
    assert resp.status_code == 200
    html = resp.text
    assert "alice/leaky-app" in html and "bob/clean-app" in html
    assert 'data-signal="secret_detected"' in html
    assert html.count('data-signal="secret_detected"') == 1


def test_admin_can_open_any_class(client: TestClient, db_session: Session,
                                  klass: Dict[str, Any]) -> None:
    login(client, make_user(db_session, "root-admin", role="admin"))
    assert client.get(f"/classes/{klass['group'].id}").status_code == 200


def test_professor_creates_class_and_manages_students(
    client: TestClient, db_session: Session, klass: Dict[str, Any]
) -> None:
    login(client, klass["prof"])
    resp = client.post(
        "/classes",
        data={"name": "Algorithms", "description": "Spring", "deadline": "2027-01-15T23:59"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    new_id = int(resp.headers["location"].rsplit("/", 1)[1])
    group = db_session.get(ClassGroup, new_id)
    assert group is not None and group.teacher_id == klass["prof"].id
    assert group.deadline is not None and group.deadline.year == 2027

    add = client.post(f"/classes/{new_id}/students", data={"username": "alice"},
                      follow_redirects=False)
    assert add.status_code == 303
    db_session.expire_all()
    assert [s.student.username for s in db_session.get(ClassGroup, new_id).students] == ["alice"]

    missing = client.post(f"/classes/{new_id}/students", data={"username": "ghost"})
    assert missing.status_code == 404

    rm = client.post(f"/classes/{new_id}/students/{klass['alice'].id}/remove",
                     follow_redirects=False)
    assert rm.status_code == 303
    db_session.expire_all()
    assert db_session.get(ClassGroup, new_id).students == []


def test_class_list_shows_only_own_classes(
    client: TestClient, db_session: Session, klass: Dict[str, Any]
) -> None:
    other = make_user(db_session, "prof-b", role="profesor")
    db_session.add(ClassGroup(name="Not Yours", teacher_id=other.id))
    db_session.commit()
    login(client, klass["prof"])
    html = client.get("/classes").text
    assert "Web 2" in html
    assert "Not Yours" not in html


# ---------------------------------------------------------------- C-004 export

def _export(client: TestClient, gid: int, fmt: str) -> Any:
    return client.get(f"/api/classes/{gid}/export?format={fmt}")


def test_export_json(client: TestClient, klass: Dict[str, Any]) -> None:
    login(client, klass["prof"])
    gid = klass["group"].id
    resp = _export(client, gid, "json")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.headers["content-disposition"] == f'attachment; filename="class_{gid}_report.json"'
    data = resp.json()
    students = {s["username"]: s for s in data["students"]}
    assert set(students) == {"alice", "bob"}
    assert students["alice"]["avg_score"] == 60.0
    assert students["alice"]["risk_signals"] == ["secret_detected"]
    assert students["alice"]["alert_count"] == 1
    assert students["bob"]["risk_signals"] == []
    assert students["bob"]["alert_count"] == 0


def test_export_csv(client: TestClient, klass: Dict[str, Any]) -> None:
    login(client, klass["prof"])
    gid = klass["group"].id
    resp = _export(client, gid, "csv")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert resp.headers["content-disposition"] == f'attachment; filename="class_{gid}_report.csv"'
    rows = list(csv.DictReader(io.StringIO(resp.text)))
    by_user = {r["username"]: r for r in rows}
    assert by_user["alice"]["risk_signals"] == "secret_detected"
    assert by_user["alice"]["alert_count"] == "1"
    assert by_user["bob"]["avg_score"] == "95.0"


def test_export_rejects_unknown_format_and_class(client: TestClient,
                                                 klass: Dict[str, Any]) -> None:
    login(client, klass["prof"])
    assert _export(client, klass["group"].id, "xml").status_code == 422
    assert _export(client, 999999, "csv").status_code == 404


def test_remove_confirmation_escapes_class_name(
    client: TestClient, db_session: Session, klass: Dict[str, Any]
) -> None:
    klass["group"].name = "O'Brien <b>"
    db_session.commit()
    login(client, klass["prof"])
    html = client.get(f"/classes/{klass['group'].id}").text
    assert 'onsubmit="return confirm(this.dataset.confirm)"' in html
    assert "O&#39;Brien &lt;b&gt;" in html
    assert "O'Brien <b>" not in html


@pytest.mark.parametrize("count", [1, 2])
def test_cramming_needs_at_least_three_commits(db_session: Session, count: int) -> None:
    repo = make_repo(db_session, make_user(db_session, f"newbie{count}"), "brand-new")
    add_commits(db_session, repo, [NOW - timedelta(hours=h + 1) for h in range(count)])
    risk = compute_repo_risk(db_session, repo, deadline=None, now=NOW)
    assert risk["window_share"] == pytest.approx(1.0)
    assert risk["cramming"] is False


def test_cramming_fires_at_three_commits(db_session: Session) -> None:
    repo = make_repo(db_session, make_user(db_session, "three"), "trio")
    add_commits(db_session, repo, [NOW - timedelta(hours=h) for h in (1, 2, 3)])
    assert compute_repo_risk(db_session, repo, deadline=None, now=NOW)["cramming"] is True
