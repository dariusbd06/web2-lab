"""Copy README badge, queue warning, read-only class reports (D-016), security headers."""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.session import create_session
from app.config import Settings, get_settings
from app.main import app
from app.models.analysis import AnalysisJob
from app.models.class_group import ClassGroup, ClassStudent
from app.models.repository import Repository
from app.models.user import User

WAITING = "Waiting for an available analysis worker…"
HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}


def _user(db: Session, gid: int, name: str, role: str = "developer") -> User:
    user = User(github_id=gid, username=name, role=role, github_access_token="t")
    db.add(user)
    db.commit()
    return user


def _login(client: TestClient, user: User) -> None:
    client.cookies.set("web2lab_session", create_session(user_id=user.id, role=user.role))


@pytest.fixture
def school(db_session: Session) -> Dict[str, Any]:
    student = _user(db_session, 9951, "stud")
    prof = _user(db_session, 9952, "prof", "profesor")
    repo = Repository(github_repo_id=99510, name="lab", full_name="stud/lab", owner_id=student.id,
                      clone_url="https://github.com/stud/lab.git", webhook_secret="s",
                      github_hook_id=3)
    group = ClassGroup(name="Web", teacher_id=prof.id)
    db_session.add_all([repo, group])
    db_session.commit()
    db_session.add(ClassStudent(class_id=group.id, user_id=student.id))
    job = AnalysisJob(repository_id=repo.id, commit_sha="a" * 40, branch="main",
                      status="COMPLETED", score=90.0, metrics={})
    db_session.add(job)
    db_session.commit()
    return {"student": student, "prof": prof, "repo": repo, "group": group, "job": job}


# ---------------------------------------------------------------- read-only reports

def test_class_teacher_reads_student_reports(client: TestClient, school: Dict[str, Any]) -> None:
    repo, job = school["repo"], school["job"]
    _login(client, school["prof"])
    assert f'href="/dashboard/repos/{repo.id}"' in client.get(
        f"/classes/{school['group'].id}").text
    page = client.get(f"/dashboard/repos/{repo.id}")
    assert page.status_code == 200
    assert "Read-only" in page.text
    for action in ("/disconnect", "/analyze", "/toggle/"):
        assert action not in page.text
    assert client.get(f"/dashboard/jobs/{job.id}").status_code == 200


@pytest.mark.parametrize("path", [
    "disconnect", "analyze", "toggle/enabled_lint", "toggle/is_public_portfolio",
])
def test_class_teacher_cannot_change_student_repo(
    client: TestClient, db_session: Session, school: Dict[str, Any], path: str
) -> None:
    repo = school["repo"]
    _login(client, school["prof"])
    assert client.post(f"/dashboard/repos/{repo.id}/{path}").status_code == 403
    assert client.delete(f"/api/repositories/{repo.id}").status_code == 403
    assert client.patch(f"/api/repositories/{repo.id}",
                        json={"enabled_lint": False}).status_code == 403
    db_session.refresh(repo)
    assert (repo.is_active, repo.enabled_lint, repo.github_hook_id) == (True, True, 3)


@pytest.mark.parametrize("who", ["other_profesor", "classmate", "not_enrolled", "disconnected"])
def test_reports_stay_private_outside_the_class(
    client: TestClient, db_session: Session, school: Dict[str, Any], who: str
) -> None:
    viewer = school["prof"]
    if who == "other_profesor":
        viewer = _user(db_session, 9953, "prof2", "profesor")
    elif who == "classmate":
        viewer = _user(db_session, 9954, "mate")
        db_session.add(ClassStudent(class_id=school["group"].id, user_id=viewer.id))
    elif who == "not_enrolled":
        db_session.query(ClassStudent).delete()
    else:
        school["repo"].is_active = False
    db_session.commit()
    _login(client, viewer)
    assert client.get(f"/dashboard/repos/{school['repo'].id}").status_code == 403
    assert client.get(f"/dashboard/jobs/{school['job'].id}").status_code == 403


def test_admin_reads_any_report(
    client: TestClient, db_session: Session, school: Dict[str, Any]
) -> None:
    _login(client, _user(db_session, 9955, "root", "admin"))
    assert client.get(f"/dashboard/repos/{school['repo'].id}").status_code == 200
    assert client.get(f"/dashboard/jobs/{school['job'].id}").status_code == 200


# ---------------------------------------------------------------- badge copy

def test_copy_readme_badge_on_repository_and_portfolio(
    client: TestClient, school: Dict[str, Any]
) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, APP_ENV="testing", APP_URL="https://w.example")
    snippet = "![Quality](https://w.example/api/badges/stud/lab/quality.svg)"
    public = client.get("/u/stud").text
    _login(client, school["student"])
    own = client.get(f"/dashboard/repos/{school['repo'].id}").text
    for page in (public, own):
        assert "Copy README Badge" in page
        assert f'data-badge-copy="{snippet}"' in page
        assert "Copied! ✓" in page
        assert "2000" in page


# ---------------------------------------------------------------- queue warning

@pytest.mark.parametrize("status, age, visible, scheduled", [
    ("QUEUED", 60, True, False), ("QUEUED", 2, False, True),
    ("RUNNING", 60, False, False), ("COMPLETED", 60, False, False),
])
def test_queue_warning_after_twenty_seconds(
    client: TestClient, db_session: Session, school: Dict[str, Any],
    status: str, age: int, visible: bool, scheduled: bool
) -> None:
    job = school["job"]
    job.status = status
    job.queued_at = datetime.now(timezone.utc) - timedelta(seconds=age)
    db_session.commit()
    _login(client, school["student"])
    repo_page = f"/dashboard/repos/{job.repository_id}"
    for path in ("/dashboard", repo_page, f"/dashboard/jobs/{job.id}"):
        page = client.get(path).text
        assert ('data-queue-warning="0"' in page) is visible, path
        assert ('data-queue-warning="1' in page) is scheduled, path  # 18s left
        assert (WAITING in page) is (visible or scheduled), path


# ---------------------------------------------------------------- security headers

@pytest.mark.parametrize("method, path", [
    ("GET", "/"), ("GET", "/docs"), ("GET", "/health"), ("GET", "/nothing-here"),
    ("GET", "/dashboard"), ("POST", "/api/webhooks/github"),
    ("GET", "/api/badges/a/b/quality.svg"),
])
def test_security_headers_on_every_response(client: TestClient, method: str, path: str) -> None:
    response = client.request(method, path, follow_redirects=False)
    for name, value in HEADERS.items():
        assert response.headers.get(name) == value, (path, name)


def test_security_headers_on_unhandled_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.web.docs as docs

    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(docs.templates, "TemplateResponse", boom)
    response = TestClient(app, raise_server_exceptions=False).get("/docs")
    assert response.status_code == 500
    assert "boom" not in response.text
    assert response.headers["x-frame-options"] == "DENY"
