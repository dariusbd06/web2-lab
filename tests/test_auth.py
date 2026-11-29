from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.session import create_session
from app.models.user import User
from app.worker.redis import get_redis_client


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


def test_github_callback_success_creates_user_and_session(client: TestClient, db_session: Session):
    redis_client = get_redis_client()
    state = "valid_test_state_123"
    redis_client.set(f"oauth_state:{state}", 1, ex=300)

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
