"""User guide at /docs (DS-011) and the Swagger reference at /api-docs."""
import os
import subprocess
import sys

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.session import create_session
from app.config import Settings, get_settings
from app.main import app
from app.models.user import User

BACK = "Back to Dashboard"


def _login(client: TestClient, db: Session) -> User:
    user = User(github_id=7301, username="docs-dev", role="developer")
    db.add(user)
    db.commit()
    client.cookies.set("web2lab_session", create_session(user_id=user.id, role=user.role))
    return user


def _settings(**values: object) -> None:
    base: dict = {"APP_ENV": "testing", "APP_DEBUG": True, "APP_URL": "",
                  "WEBHOOK_SECRET_GLOBAL": "test_global_secret_123"}
    app.dependency_overrides[get_settings] = lambda: Settings(**{**base, **values})


def test_guide_is_public(client: TestClient) -> None:
    resp = client.get("/docs")
    assert resp.status_code == 200
    assert "How it works" in resp.text
    assert BACK in resp.text
    assert 'href="/dashboard"' in resp.text
    assert "swagger-ui" not in resp.text
    assert 'href="/u/' not in resp.text


def test_guide_links_portfolio_when_logged_in(client: TestClient, db_session: Session) -> None:
    _login(client, db_session)
    resp = client.get("/docs")
    assert resp.status_code == 200
    assert BACK in resp.text
    assert 'href="/u/docs-dev"' in resp.text


def test_dashboard_navigation_links_to_guide(client: TestClient, db_session: Session) -> None:
    _login(client, db_session)
    resp = client.get("/dashboard")
    assert 'href="/docs"' in resp.text
    assert "Guide &amp; API" in resp.text


def test_guide_explains_every_check(client: TestClient) -> None:
    text = client.get("/docs").text
    for name in ("Lint", "Tests", "Complexity", "Audit", "Secrets", "PR comments"):
        assert f">{name}</h3>" in text
    assert "Not active yet" in text


def test_webhook_url_comes_from_app_url(client: TestClient) -> None:
    _settings(APP_URL="https://public.example.test/")
    assert "https://public.example.test/api/webhooks/github" in client.get("/docs").text


def test_webhook_url_falls_back_to_request_address(client: TestClient) -> None:
    _settings()
    assert "http://testserver/api/webhooks/github" in client.get("/docs").text


def test_guide_never_shows_webhook_secret(client: TestClient, db_session: Session) -> None:
    _login(client, db_session)
    assert "test_global_secret_123" not in client.get("/docs").text


def test_guide_hides_advanced_reference_without_debug(client: TestClient) -> None:
    _settings(APP_DEBUG=False)
    resp = client.get("/docs")
    assert resp.status_code == 200
    assert 'href="/api-docs' not in resp.text


def test_swagger_moved_to_api_docs(client: TestClient) -> None:
    resp = client.get("/api-docs")
    assert resp.status_code == 200
    assert "swagger-ui" in resp.text
    assert "/api-docs/oauth2-redirect" in resp.text
    assert 'href="/api-docs"' in client.get("/docs").text


def test_without_debug_only_swagger_is_disabled() -> None:
    # The Swagger route is fixed at import time, so this needs a fresh interpreter
    code = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "c = TestClient(app)\n"
        "assert c.get('/api-docs').status_code == 404\n"
        "assert c.get('/docs').status_code == 200\n"
    )
    env = {**os.environ, "APP_DEBUG": "false"}
    run = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
