from typing import List

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.session import create_session
from app.models.repository import Repository
from app.models.user import User
from app.services import github as github_service
from app.services.github import GitHubService


@pytest.fixture
def github_api(monkeypatch: pytest.MonkeyPatch) -> List[httpx.Request]:
    """GitHub's REST API faked at the HTTP layer; returns the requests received."""
    seen: List[httpx.Request] = []
    repos = [
        {"id": 12345, "name": "sample-repo", "full_name": "developer/sample-repo",
         "clone_url": "https://github.com/developer/sample-repo.git",
         "default_branch": "main", "permissions": {"admin": True}},
        {"id": 99001, "name": "my-cool-app", "full_name": "connect-tester/my-cool-app",
         "clone_url": "https://github.com/connect-tester/my-cool-app.git",
         "default_branch": "main", "permissions": {"admin": True}},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "POST":
            return httpx.Response(201, json={"id": 987654})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(200, json=repos)

    real_client = httpx.Client
    monkeypatch.setattr(
        github_service.httpx, "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    return seen


def test_mock_prefixed_token_is_sent_to_github(github_api: List[httpx.Request]) -> None:
    GitHubService(access_token="mock_token").create_repo_webhook("a/b", "https://x.test", "s")
    assert [(r.method, r.url.path) for r in github_api] == [("POST", "/repos/a/b/hooks")]


def test_list_github_repositories(
    client: TestClient, db_session: Session, github_api: List[httpx.Request]
):
    user = User(
        github_id=5001,
        username="repo-owner",
        role="developer",
        github_access_token="mock_token_123",
    )
    db_session.add(user)
    db_session.commit()

    token = create_session(user_id=user.id, role=user.role)
    client.cookies.set("web2lab_session", token)

    response = client.get("/api/repositories/github")
    assert response.status_code == 200
    repos = response.json()
    assert len(repos) >= 1
    assert repos[0]["name"] == "sample-repo"


def test_connect_and_disconnect_repository(
    client: TestClient, db_session: Session, github_api: List[httpx.Request]
):
    user = User(
        github_id=5002,
        username="connect-tester",
        role="developer",
        github_access_token="mock_token_456",
    )
    db_session.add(user)
    db_session.commit()

    token = create_session(user_id=user.id, role=user.role)
    client.cookies.set("web2lab_session", token)

    # 1. Connect repository
    payload = {
        "github_repo_id": 99001,
        "name": "my-cool-app",
        "full_name": "connect-tester/my-cool-app",
        "clone_url": "https://github.com/connect-tester/my-cool-app.git",
        "default_branch": "main",
        "enabled_lint": True,
        "enabled_tests": True,
        "enabled_complexity": True,
        "enabled_audit": True,
        "enabled_secrets": True,
        "enabled_pr_comments": True,
    }
    resp_connect = client.post("/api/repositories/connect", json=payload)
    assert resp_connect.status_code == 200
    data = resp_connect.json()
    assert data["status"] == "connected"
    repo_id = data["repository_id"]

    # Verify repository saved in DB with generated webhook_secret
    repo = db_session.query(Repository).filter(Repository.id == repo_id).first()
    assert repo is not None
    assert repo.webhook_secret is not None
    assert len(repo.webhook_secret) > 16
    assert repo.github_hook_id == 987654

    # 2. Update check toggles
    patch_resp = client.patch(
        f"/api/repositories/{repo_id}",
        json={"enabled_tests": False, "enabled_secrets": False},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["enabled_tests"] is False
    assert patch_resp.json()["enabled_secrets"] is False

    # 3. Disconnect repository
    del_resp = client.delete(f"/api/repositories/{repo_id}")
    assert del_resp.status_code == 200
    db_session.refresh(repo)
    assert repo.is_active is False
    assert repo.github_hook_id is None
