"""POST /api/repositories/connect cannot take over repositories; Re-run needs a completed Analiză."""
from typing import Any, Dict, List

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.session import create_session
from app.models.analysis import AnalysisJob
from app.models.repository import Repository
from app.models.user import User
from app.services.github import GitHubService

RERUN = "Re-run analysis"


def _gh(repo_id: int, full_name: str, admin: bool = True) -> Dict[str, Any]:
    return {"id": repo_id, "name": full_name.split("/")[1], "full_name": full_name,
            "clone_url": f"https://github.com/{full_name}.git", "default_branch": "main",
            "permissions": {"admin": admin}}


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Dict[str, List[Any]]:
    fake: Dict[str, List[Any]] = {"repos": [], "hooks": []}

    def create(self: GitHubService, full_name: str, webhook_url: str, webhook_secret: str) -> int:
        fake["hooks"].append(full_name)
        return 11

    monkeypatch.setattr(GitHubService, "list_user_repos", lambda self: fake["repos"])
    monkeypatch.setattr(GitHubService, "create_repo_webhook", create)
    return fake


def _user(db: Session, gid: int, username: str) -> User:
    user = User(github_id=gid, username=username, role="developer", github_access_token="t")
    db.add(user)
    db.commit()
    return user


def _login(client: TestClient, user: User) -> None:
    client.cookies.set("web2lab_session", create_session(user_id=user.id, role=user.role))


def _repo(db: Session, owner: User, gid: int, full_name: str, **values: Any) -> Repository:
    repo = Repository(github_repo_id=gid, name=full_name.split("/")[1], full_name=full_name,
                      owner_id=owner.id, clone_url=f"https://github.com/{full_name}.git", **values)
    db.add(repo)
    db.commit()
    return repo


def _post(client: TestClient, gid: int, full_name: str, clone_url: str = "") -> httpx.Response:
    return client.post("/api/repositories/connect", json={
        "github_repo_id": gid, "name": full_name.split("/")[1], "full_name": full_name,
        "clone_url": clone_url or f"https://github.com/{full_name}.git"})


@pytest.mark.parametrize("gid, full_name", [
    (700, "victim/app"),       # both identifiers of the victim
    (999, "victim/app"),       # only the name
    (700, "attacker/own"),     # only the GitHub id
])
def test_api_cannot_take_over_connected_repo(
    client: TestClient, db_session: Session, github: Dict[str, List[Any]],
    gid: int, full_name: str,
) -> None:
    victim = _user(db_session, 7001, "victim")
    repo = _repo(db_session, victim, 700, "victim/app", webhook_secret="s", github_hook_id=1)
    attacker = _user(db_session, 7002, "attacker")
    github["repos"] = [_gh(gid, full_name)]  # even with admin access on GitHub
    _login(client, attacker)
    resp = _post(client, gid, full_name)
    db_session.refresh(repo)
    assert resp.status_code in (403, 409)
    assert (repo.owner_id, repo.full_name, repo.webhook_secret) == (victim.id, "victim/app", "s")
    assert github["hooks"] == []


@pytest.mark.parametrize("repos", [[], [_gh(700, "victim/app", admin=False)]])
def test_api_requires_github_admin_access(
    client: TestClient, db_session: Session, github: Dict[str, List[Any]], repos: List[Any]
) -> None:
    victim = _user(db_session, 7001, "victim")
    repo = _repo(db_session, victim, 700, "victim/app", is_active=False)
    github["repos"] = repos
    _login(client, _user(db_session, 7002, "attacker"))
    resp = _post(client, 700, "victim/app")
    db_session.refresh(repo)
    assert resp.status_code == 403
    assert repo.owner_id == victim.id
    assert github["hooks"] == []


def test_api_ignores_caller_supplied_repository_details(
    client: TestClient, db_session: Session, github: Dict[str, List[Any]]
) -> None:
    github["repos"] = [_gh(800, "dev/real")]
    _login(client, _user(db_session, 7003, "dev"))
    resp = _post(client, 800, "victim/future", clone_url="https://evil.example/x.git")
    assert resp.status_code == 200
    repo = db_session.query(Repository).filter_by(github_repo_id=800).one()
    assert (repo.full_name, repo.clone_url) == ("dev/real", "https://github.com/dev/real.git")
    assert github["hooks"] == ["dev/real"]


def test_conflicting_records_are_refused_not_crashed(
    client: TestClient, db_session: Session, github: Dict[str, List[Any]]
) -> None:
    user = _user(db_session, 7003, "dev")
    _repo(db_session, user, 800, "dev/old-name")
    _repo(db_session, _user(db_session, 7001, "victim"), 801, "dev/new-name", webhook_secret="s")
    github["repos"] = [_gh(800, "dev/new-name")]
    _login(client, user)
    assert _post(client, 800, "dev/new-name").status_code == 409
    resp = client.post("/dashboard/connect", data={"github_repo_id": 800}, follow_redirects=False)
    assert resp.headers["location"] == "/dashboard?connect_error=taken"


def test_api_reports_github_failure(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(self: GitHubService) -> List[Dict[str, Any]]:
        raise httpx.ConnectError("down")

    monkeypatch.setattr(GitHubService, "list_user_repos", boom)
    _login(client, _user(db_session, 7003, "dev"))
    assert _post(client, 800, "dev/real").status_code == 502


@pytest.mark.parametrize("jobs, message", [
    ([], "Waiting for first push"),
    ([("QUEUED", "main")], "Waiting for the first analysis of main"),
    ([("RUNNING", "main")], "Waiting for the first analysis of main"),
    ([("FAILED", "main")], "No completed analysis of main yet"),
    ([("COMPLETED", "feature/x")], "No completed analysis of main yet"),
])
def test_rerun_hidden_without_completed_analysis(
    client: TestClient, db_session: Session, jobs: List[Any], message: str
) -> None:
    user = _user(db_session, 7003, "dev")
    repo = _repo(db_session, user, 800, "dev/real")
    for status, branch in jobs:
        db_session.add(AnalysisJob(repository_id=repo.id, commit_sha="a" * 40, branch=branch,
                                   status=status))
    db_session.commit()
    _login(client, user)
    text = client.get("/dashboard").text
    assert RERUN not in text
    assert message in text


def test_rerun_shown_after_completed_analysis(client: TestClient, db_session: Session) -> None:
    user = _user(db_session, 7003, "dev")
    repo = _repo(db_session, user, 800, "dev/real")
    for status in ("COMPLETED", "FAILED"):
        db_session.add(AnalysisJob(repository_id=repo.id, commit_sha="a" * 40, branch="main",
                                   status=status))
    db_session.commit()
    _login(client, user)
    assert RERUN in client.get("/dashboard").text
