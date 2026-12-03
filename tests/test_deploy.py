"""Render deployment: serving, database URL, public URLs, Blueprint, worker without Docker."""
import logging
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import parse_qs, urlparse

import docker.errors
import pytest
import yaml
from fastapi.testclient import TestClient

import docker
from app import serve
from app.config import Settings, get_settings
from app.main import app
from app.worker import runner

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = "https://web2-lab.onrender.com"


def settings(**values: Any) -> Settings:
    base: Dict[str, Any] = {"APP_ENV": "testing", "APP_URL": "", "RENDER_EXTERNAL_URL": "",
                            "GITHUB_REDIRECT_URI": "", "APP_HOST": "0.0.0.0", "APP_PORT": 8000}
    return Settings(_env_file=None, **{**base, **values})


@pytest.mark.parametrize("given, expected", [
    ("postgres://u:p@h:5432/d", "postgresql+psycopg2://u:p@h:5432/d"),
    ("postgresql://u:p@h/d", "postgresql+psycopg2://u:p@h/d"),
    ("postgresql+asyncpg://u:p@h/d", "postgresql+psycopg2://u:p@h/d"),
    ("postgresql+psycopg2://u:p%40x@h/d?sslmode=require",
     "postgresql+psycopg2://u:p%40x@h/d?sslmode=require"),
    ("sqlite:///:memory:", "sqlite:///:memory:"),
])
def test_database_url_is_normalised(given: str, expected: str) -> None:
    assert settings(DATABASE_URL=given).DATABASE_URL == expected


@pytest.mark.parametrize("values, public, callback", [
    ({"APP_URL": "https://a.example/"}, "https://a.example",
     "https://a.example/auth/github/callback"),
    ({"RENDER_EXTERNAL_URL": PUBLIC}, PUBLIC, f"{PUBLIC}/auth/github/callback"),
    ({"APP_URL": "https://a.example", "RENDER_EXTERNAL_URL": PUBLIC}, "https://a.example",
     "https://a.example/auth/github/callback"),
    ({"APP_URL": "https://a.example", "GITHUB_REDIRECT_URI": "https://b.example/cb"},
     "https://a.example", "https://b.example/cb"),
])
def test_public_and_callback_urls(values: Dict[str, str], public: str, callback: str) -> None:
    s = settings(**values)
    assert (s.public_url, s.oauth_callback_url) == (public, callback)


def test_login_sends_the_configured_callback(client: TestClient) -> None:
    app.dependency_overrides[get_settings] = lambda: settings(RENDER_EXTERNAL_URL=PUBLIC)
    location = client.get("/auth/github/login", follow_redirects=False).headers["location"]
    query = parse_qs(urlparse(location).query)
    assert query["redirect_uri"] == [f"{PUBLIC}/auth/github/callback"]
    assert query["scope"] == ["read:user,user:email,repo,write:repo_hook"]
    assert query["state"][0]
    assert "localhost" not in location


def test_guide_uses_render_url(client: TestClient) -> None:
    app.dependency_overrides[get_settings] = lambda: settings(RENDER_EXTERNAL_URL=PUBLIC)
    assert f"{PUBLIC}/api/webhooks/github" in client.get("/docs").text


@pytest.mark.parametrize("port, expected", [("12345", 12345), (None, 8000)])
def test_serve_migrates_then_binds_all_interfaces(
    monkeypatch: pytest.MonkeyPatch, port: str, expected: int
) -> None:
    events: List[Any] = []
    monkeypatch.setattr(serve, "get_settings", lambda: settings(APP_HOST="localhost"))
    monkeypatch.setattr(serve.command, "upgrade", lambda cfg, rev: events.append(("up", rev)))
    monkeypatch.setattr(serve.uvicorn, "run",
                        lambda target, **kw: events.append((target, kw["host"], kw["port"])))
    if port:
        monkeypatch.setenv("PORT", port)
    else:
        monkeypatch.delenv("PORT", raising=False)
    serve.main()
    assert events == [("up", "head"), ("app.main:app", "0.0.0.0", expected)]


def test_failed_migration_stops_the_server(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(cfg: Any, rev: str) -> None:
        raise RuntimeError("no database")

    started: List[str] = []
    monkeypatch.setattr(serve.command, "upgrade", boom)
    monkeypatch.setattr(serve.uvicorn, "run", lambda *a, **k: started.append("run"))
    with pytest.raises(RuntimeError):
        serve.main()
    assert started == []


class _Docker:
    def __init__(self, ping_error: bool = False, image_missing: bool = False) -> None:
        self.ping_error = ping_error
        outer_missing = image_missing

        class Images:
            def get(self, name: str) -> None:
                if outer_missing:
                    raise docker.errors.ImageNotFound("missing")

        self.images = Images()

    def ping(self) -> bool:
        if self.ping_error:
            raise docker.errors.DockerException("Error while fetching server API version")
        return True


@pytest.mark.parametrize("client_args, message", [
    ({"ping_error": True}, "Docker daemon is unavailable"),
    ({"image_missing": True}, "docker build"),
])
def test_worker_without_docker_exits_clearly_and_takes_no_jobs(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
    client_args: Dict[str, bool], message: str
) -> None:
    started: List[str] = []
    monkeypatch.setattr(docker, "from_env", lambda: _Docker(**client_args))
    monkeypatch.setattr(runner, "Worker", lambda *a, **k: started.append("worker"))
    with caplog.at_level(logging.ERROR), pytest.raises(SystemExit) as stop:
        runner.main()
    assert stop.value.code == 1
    assert message in caplog.text
    assert started == []


def test_blueprint_declares_free_web_database_and_key_value() -> None:
    blueprint = yaml.safe_load((ROOT / "render.yaml").read_text())
    services = {s["type"]: s for s in blueprint["services"]}
    web, kv, [database] = services["web"], services["keyvalue"], blueprint["databases"]
    assert [web["plan"], kv["plan"], database["plan"]] == ["free"] * 3
    assert web["startCommand"] == "python -m app.serve"
    assert web["healthCheckPath"] == "/health"
    assert (kv["ipAllowList"], kv["maxmemoryPolicy"]) == ([], "noeviction")
    assert database["ipAllowList"] == []
    env = {e["key"]: e for e in web["envVars"]}
    assert env["DATABASE_URL"]["fromDatabase"] == {"name": database["name"],
                                                   "property": "connectionString"}
    assert env["REDIS_URL"]["fromService"] == {"type": "keyvalue", "name": kv["name"],
                                               "property": "connectionString"}
    assert env["APP_ENV"]["value"] == "production"
    assert env["APP_DEBUG"]["value"] == "false"
    for secret in ("SECRET_KEY", "WEBHOOK_SECRET_GLOBAL"):
        assert env[secret] == {"key": secret, "generateValue": True}
    for secret in ("GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET"):
        assert env[secret] == {"key": secret, "sync": False}
