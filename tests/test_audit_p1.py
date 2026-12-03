"""Audit P1: landing page, logout, disconnect, auto-refresh, ADMIN_GITHUB_LOGINS, docs."""
import importlib
from pathlib import Path
from typing import Any, List

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.session import create_session, get_session
from app.config import Settings, get_settings
from app.main import app
from app.models.analysis import AnalysisJob
from app.models.repository import Repository
from app.models.user import User
from app.services.github import GitHubService
from app.worker.redis import get_redis_client

ROOT = Path(__file__).resolve().parent.parent
HTML = {"Accept": "text/html,application/xhtml+xml"}


def _user(db: Session, gid: int, name: str, role: str = "developer") -> User:
    user = User(github_id=gid, username=name, role=role, github_access_token="t")
    db.add(user)
    db.commit()
    return user


def _login(client: TestClient, user: User) -> str:
    token = create_session(user_id=user.id, role=user.role)
    client.cookies.set("web2lab_session", token)
    return token


def _repo(db: Session, owner: User, **values: Any) -> Repository:
    repo = Repository(github_repo_id=owner.github_id * 10, name="lab",
                      full_name=f"{owner.username}/lab", owner_id=owner.id,
                      clone_url="https://github.com/x/lab.git", webhook_secret="s",
                      github_hook_id=55, **values)
    db.add(repo)
    db.commit()
    return repo


def test_browser_gets_landing_page(client: TestClient) -> None:
    resp = client.get("/", headers=HTML)
    assert resp.status_code == 200
    assert "Sign in with GitHub" in resp.text
    assert 'href="/auth/github/login"' in resp.text
    assert client.get("/").json()["message"] == "Welcome to web2-lab API"


def test_signed_in_browser_goes_to_dashboard(client: TestClient, db_session: Session) -> None:
    _login(client, _user(db_session, 9901, "p1"))
    resp = client.get("/", headers=HTML, follow_redirects=False)
    assert (resp.status_code, resp.headers["location"]) == (303, "/dashboard")


def test_logout_button_ends_the_session(client: TestClient, db_session: Session) -> None:
    token = _login(client, _user(db_session, 9901, "p1"))
    assert 'action="/logout"' in client.get("/dashboard").text
    resp = client.post("/logout", follow_redirects=False)
    assert (resp.status_code, resp.headers["location"]) == (303, "/")
    assert 'web2lab_session=""' in resp.headers["set-cookie"]
    assert get_session(token) is None
    assert 'action="/logout"' not in client.get("/docs").text


@pytest.mark.parametrize("deleted", [True, False])
def test_disconnect_from_dashboard(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch, deleted: bool
) -> None:
    calls: List[int] = []

    def delete(self: GitHubService, full_name: str, hook_id: int) -> bool:
        calls.append(hook_id)
        if not deleted:
            raise httpx.ConnectError("down")
        return True

    monkeypatch.setattr(GitHubService, "delete_repo_webhook", delete)
    user = _user(db_session, 9901, "p1")
    repo = _repo(db_session, user)
    _login(client, user)
    page = client.get("/dashboard").text
    assert f'action="/dashboard/repos/{repo.id}/disconnect"' in page
    assert "data-confirm=" in page
    resp = client.post(f"/dashboard/repos/{repo.id}/disconnect", follow_redirects=False)
    db_session.refresh(repo)
    assert resp.status_code == 303
    assert (repo.is_active, repo.github_hook_id, calls) == (False, None, [55])
    after = client.get(resp.headers["location"]).text
    assert "was disconnected" in after
    assert ("remove the webhook on GitHub" in after) is (not deleted)


def test_cannot_disconnect_someone_elses_repo(client: TestClient, db_session: Session) -> None:
    repo = _repo(db_session, _user(db_session, 9901, "owner"))
    _login(client, _user(db_session, 9902, "other"))
    assert client.post(f"/dashboard/repos/{repo.id}/disconnect").status_code == 403
    db_session.refresh(repo)
    assert repo.is_active is True


@pytest.mark.parametrize("status, refreshes", [
    ("QUEUED", True), ("RUNNING", True), ("COMPLETED", False), ("FAILED", False),
    ("CANCELLED", False),
])
def test_repository_page_refreshes_only_while_analysing(
    client: TestClient, db_session: Session, status: str, refreshes: bool
) -> None:
    user = _user(db_session, 9901, "p1")
    repo = _repo(db_session, user)
    db_session.add(AnalysisJob(repository_id=repo.id, commit_sha="a" * 40, branch="main",
                               status=status))
    db_session.commit()
    _login(client, user)
    assert ('data-auto-refresh="5"' in client.get(f"/dashboard/repos/{repo.id}").text) is refreshes


@pytest.mark.parametrize("configured, role", [
    ("someone, DariusBD06 ", "admin"), ("", "developer"), ("dariusbd0", "developer"),
])
def test_admin_github_logins(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch,
    configured: str, role: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/login/oauth/access_token":
            return httpx.Response(200, json={"access_token": "t"})
        return httpx.Response(200, json={"id": 9950, "login": "dariusbd06"})

    real = httpx.Client
    monkeypatch.setattr(importlib.import_module("app.auth.router").httpx, "Client",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, APP_ENV="testing", ADMIN_GITHUB_LOGINS=configured)
    get_redis_client().set("oauth_state:s9", 1, ex=60)
    client.cookies.set("web2lab_oauth_state", "s9")
    resp = client.get("/auth/github/callback?code=c&state=s9", follow_redirects=False)
    assert resp.status_code == 302
    assert db_session.query(User).filter_by(github_id=9950).one().role == role


def test_readme_and_research_cover_what_was_asked() -> None:
    readme = (ROOT / "README.md").read_text()
    for heading in ("## Architecture", "## How it works", "## Sandbox security", "## Setup",
                    "## Known limitations"):
        assert heading in readme
    research = (ROOT / "docs" / "RESEARCH.md").read_text()
    for name in ("SonarQube", "Codacy", "Code Climate", "GitHub Actions", "FastAPI", "RQ",
                 "network", "https://"):
        assert name in research
