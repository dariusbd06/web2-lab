import importlib

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.session import create_session
from app.models.user import User
from app.worker.redis import get_redis_client


def _fake_github(monkeypatch: pytest.MonkeyPatch, token_status: int = 200) -> list:
    """Replace GitHub's OAuth endpoints at the HTTP layer; returns the requests received."""
    seen: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/login/oauth/access_token":
            body = {"access_token": "t"} if token_status == 200 else {"error": "bad_code"}
            return httpx.Response(token_status, json=body)
        return httpx.Response(200, json={"id": 9999, "login": "mock-tester", "email": None,
                                         "avatar_url": None})

    real_client = httpx.Client
    router_module = importlib.import_module("app.auth.router")
    monkeypatch.setattr(
        router_module.httpx, "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    return seen


def test_github_login_redirect(client: TestClient):
    response = client.get("/api/auth/github/login", follow_redirects=False)
    assert response.status_code == 302
    location = response.headers["location"]
    assert "github.com/login/oauth/authorize" in location
    assert "state=" in location


def test_github_callback_invalid_state(client: TestClient):
    response = client.get("/api/auth/github/callback?code=mock_code&state=non_existent_state")
    assert response.status_code == 400
    assert "Invalid or expired OAuth state parameter" in response.json()["detail"]


def test_github_callback_success_creates_user_and_session(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
):
    _fake_github(monkeypatch)
    redis_client = get_redis_client()
    state = "valid_test_state_123"
    redis_client.set(f"oauth_state:{state}", 1, ex=300)
    client.cookies.set("web2lab_oauth_state", state)

    response = client.get(
        f"/auth/github/callback?code=mock_code_abc&state={state}",
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert response.headers["location"] == "/dashboard"
    assert "web2lab_session" in response.cookies

    # Verify user created in DB
    user = db_session.query(User).filter(User.username == "mock-tester").first()
    assert user is not None
    assert user.github_id == 9999
    assert user.role == "developer"


def test_github_callback_has_no_test_shortcut(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
):
    """Even in the testing environment, every code is exchanged with GitHub."""
    seen = _fake_github(monkeypatch, token_status=400)
    get_redis_client().set("oauth_state:s1", 1, ex=300)
    client.cookies.set("web2lab_oauth_state", "s1")

    response = client.get("/auth/github/callback?code=mock_code_abc&state=s1",
                          follow_redirects=False)

    assert response.status_code == 400
    assert [r.url.path for r in seen] == ["/login/oauth/access_token"]
    assert "web2lab_session" not in response.cookies
    assert db_session.query(User).filter(User.username == "mock-tester").count() == 0


def test_get_me_authenticated_and_unauthenticated(client: TestClient, db_session: Session):
    # Unauthenticated
    resp_unauth = client.get("/api/auth/me")
    assert resp_unauth.status_code == 401

    # Authenticated
    user = User(github_id=8888, username="session-user", role="developer")
    db_session.add(user)
    db_session.commit()

    token = create_session(user_id=user.id, role=user.role)
    client.cookies.set("web2lab_session", token)

    resp_auth = client.get("/api/auth/me")
    assert resp_auth.status_code == 200
    data = resp_auth.json()
    assert data["username"] == "session-user"
    assert data["role"] == "developer"


def test_role_based_access_control(client: TestClient, db_session: Session):
    dev_user = User(github_id=7701, username="dev-user", role="developer")
    prof_user = User(github_id=7702, username="prof-user", role="profesor")
    db_session.add_all([dev_user, prof_user])
    db_session.commit()

    # Developer accessing dev endpoints
    dev_token = create_session(user_id=dev_user.id, role=dev_user.role)
    client.cookies.set("web2lab_session", dev_token)

    me_resp = client.get("/api/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["role"] == "developer"
