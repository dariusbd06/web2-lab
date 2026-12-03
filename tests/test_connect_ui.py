"""Connect a repository from /dashboard, public webhook URL, portfolio nav, worker scheduler."""
from typing import Any, Dict, List, Optional

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.session import create_session
from app.config import Settings, get_settings
from app.main import app
from app.models.repository import Repository
from app.models.user import User
from app.services.github import GitHubService
from app.worker import runner


def _gh(repo_id: int, name: str, admin: bool = True, private: bool = False) -> Dict[str, Any]:
    return {"id": repo_id, "name": name, "full_name": f"conn-dev/{name}", "private": private,
            "clone_url": f"https://github.com/conn-dev/{name}.git", "default_branch": "trunk",
            "permissions": {"admin": admin}}


class FakeGitHub:
    def __init__(self) -> None:
        self.repos: List[Dict[str, Any]] = [_gh(501, "alpha"), _gh(502, "readonly", admin=False)]
        self.hook_id: Optional[int] = 4242
        self.hooks: List[str] = []


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    fake = FakeGitHub()

    def create(self: GitHubService, full_name: str, webhook_url: str,
               webhook_secret: str) -> Optional[int]:
        fake.hooks.append(webhook_url)
        return fake.hook_id

    monkeypatch.setattr(GitHubService, "list_user_repos", lambda self: fake.repos)
    monkeypatch.setattr(GitHubService, "create_repo_webhook", create)
    return fake


def _user(db: Session, gid: int, username: str) -> User:
    user = User(github_id=gid, username=username, role="developer", github_access_token="t")
    db.add(user)
    db.commit()
    return user


def _login(client: TestClient, user: User) -> None:
    client.cookies.set("web2lab_session", create_session(user_id=user.id, role=user.role))


def _public_url(url: str) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(APP_ENV="testing", APP_URL=url)


def _connect(client: TestClient, repo_id: int) -> httpx.Response:
    return client.post("/dashboard/connect", data={"github_repo_id": repo_id},
                       follow_redirects=False)


def _existing(db: Session, owner: User, **values: Any) -> Repository:
    base: Dict[str, Any] = {"github_repo_id": 501, "name": "alpha", "full_name": "conn-dev/alpha",
                            "clone_url": "https://github.com/conn-dev/alpha.git",
                            "owner_id": owner.id}
    repo = Repository(**{**base, **values})
    db.add(repo)
    db.commit()
    return repo


def test_dashboard_offers_connect_button(client: TestClient, db_session: Session) -> None:
    _login(client, _user(db_session, 6001, "conn-dev"))
    text = client.get("/dashboard").text
    assert "Connect repository" in text
    assert 'hx-get="/dashboard/connect"' in text
    assert "<dialog" in text
    assert "repositories API" not in text


def test_connect_list_shows_only_administered_repos(
    client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    _login(client, _user(db_session, 6001, "conn-dev"))
    text = client.get("/dashboard/connect").text
    assert "conn-dev/alpha" in text
    assert "conn-dev/readonly" not in text


def test_connect_list_reports_github_failure(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(self: GitHubService) -> List[Dict[str, Any]]:
        raise httpx.ConnectError("down")

    monkeypatch.setattr(GitHubService, "list_user_repos", boom)
    _login(client, _user(db_session, 6001, "conn-dev"))
    resp = client.get("/dashboard/connect")
    assert resp.status_code == 200
    assert "Could not reach GitHub" in resp.text


def test_connect_requires_login(client: TestClient, github: FakeGitHub) -> None:
    assert _connect(client, 501).status_code == 303
    assert github.hooks == []


def test_connect_saves_github_details_and_uses_app_url(
    client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    user = _user(db_session, 6001, "conn-dev")
    _login(client, user)
    _public_url("https://public.example.test/")
    resp = _connect(client, 501)
    repo = db_session.query(Repository).filter_by(github_repo_id=501).one()
    assert resp.status_code == 303
    assert resp.headers["location"] == f"/dashboard?connected={repo.id}"
    assert (repo.owner_id, repo.full_name, repo.default_branch) == (user.id, "conn-dev/alpha",
                                                                    "trunk")
    assert repo.github_hook_id == 4242
    assert github.hooks == ["https://public.example.test/api/webhooks/github"]
    assert "is connected" in client.get(resp.headers["location"]).text


def test_connect_rejects_repo_without_admin_access(
    client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    _login(client, _user(db_session, 6001, "conn-dev"))
    resp = _connect(client, 502)
    assert resp.headers["location"] == "/dashboard?connect_error=unavailable"
    assert db_session.query(Repository).filter_by(github_repo_id=502).count() == 0
    assert github.hooks == []


def test_connect_cannot_take_over_another_users_repo(
    client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    other = _user(db_session, 6002, "other-dev")
    repo = _existing(db_session, other, webhook_secret="keep-me", github_hook_id=1)
    _login(client, _user(db_session, 6001, "conn-dev"))
    resp = _connect(client, 501)
    db_session.refresh(repo)
    assert resp.headers["location"] == "/dashboard?connect_error=taken"
    assert (repo.owner_id, repo.webhook_secret) == (other.id, "keep-me")
    assert github.hooks == []


def test_connect_claims_webhook_stub(
    client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    # The webhook creates untracked repos under a fallback owner, without a secret
    repo = _existing(db_session, _user(db_session, 6002, "fallback"))
    user = _user(db_session, 6001, "conn-dev")
    _login(client, user)
    _connect(client, 501)
    db_session.refresh(repo)
    assert repo.owner_id == user.id


def test_failed_webhook_is_reported(
    client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    github.hook_id = None
    _login(client, _user(db_session, 6001, "conn-dev"))
    resp = _connect(client, 501)
    assert resp.headers["location"].endswith("&webhook=missing")
    assert "webhook was not added" in client.get(resp.headers["location"]).text
    # still offered, so the webhook can be retried
    assert "Retry webhook" in client.get("/dashboard/connect").text


def test_failed_reregistration_keeps_working_secret(
    client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    user = _user(db_session, 6001, "conn-dev")
    repo = _existing(db_session, user, webhook_secret="old-secret", github_hook_id=7,
                     is_active=False, enabled_tests=False)
    github.hook_id = None
    _login(client, user)
    _connect(client, 501)
    db_session.refresh(repo)
    assert (repo.webhook_secret, repo.github_hook_id) == ("old-secret", 7)
    assert repo.is_active is True
    assert repo.enabled_tests is False


def test_api_connect_uses_app_url(
    client: TestClient, db_session: Session, github: FakeGitHub
) -> None:
    _login(client, _user(db_session, 6001, "conn-dev"))
    _public_url("https://public.example.test")
    resp = client.post("/api/repositories/connect", json={
        "github_repo_id": 501, "name": "alpha", "full_name": "conn-dev/alpha",
        "clone_url": "https://github.com/conn-dev/alpha.git"})
    assert resp.status_code == 200
    assert github.hooks == ["https://public.example.test/api/webhooks/github"]


def test_public_url_falls_back_to_host_and_port() -> None:
    assert Settings(APP_URL="", APP_HOST="h", APP_PORT=1).public_url == "http://h:1"


def test_guide_connects_from_dashboard(client: TestClient) -> None:
    text = client.get("/docs").text
    assert "Connect repository" in text
    assert "/api/repositories/connect\" " not in text
    assert "There is no connect button yet" not in text


def test_portfolio_links_dashboard_only_when_signed_in(
    client: TestClient, db_session: Session
) -> None:
    user = _user(db_session, 6001, "conn-dev")
    assert 'href="/dashboard"' not in client.get("/u/conn-dev").text
    _login(client, user)
    assert 'href="/dashboard"' in client.get("/u/conn-dev").text


def test_worker_runs_with_scheduler(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: Dict[str, Any] = {}

    class FakeWorker:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def work(self, **kwargs: Any) -> None:
            calls.update(kwargs)

    class FakeRedis:
        def ping(self) -> bool:
            return True

    monkeypatch.setattr(runner, "docker_problem", lambda: None)  # no daemon needed here
    monkeypatch.setattr(runner, "Worker", FakeWorker)
    monkeypatch.setattr(runner.redis, "from_url", lambda url: FakeRedis())
    runner.main()
    assert calls == {"with_scheduler": True}
