"""Audit P0: lint status, symlinks, exact-commit clone, webhooks, OAuth state, OpenAPI, audit."""
import hashlib
import hmac
import json
import os
import subprocess
import sys
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.worker.tasks as tasks
from app.analyzer.checks import (
    RUFF_COMMAND,
    calculate_diff_metrics,
    calculate_python_complexity,
    detect_languages,
    lint_run,
)
from app.analyzer.sandbox import ContainerOutput, is_allowed_clone_url, shallow_clone_repo
from app.analyzer.secrets import scan_directory_for_secrets, scan_file_for_secrets
from app.models.analysis import AnalysisJob
from app.models.repository import Repository
from app.models.user import User
from app.services.badges import _badge_content
from app.services.pr_commenter import format_pr_comment_body

GLOBAL = "test_global_secret_123"
FINDING = json.dumps([{"code": "F401", "filename": "/workspace/a.py",
                       "location": {"row": 1}, "message": "unused"}])


# ---------------------------------------------------------------- lint

def test_ruff_ignores_repository_config_and_writes_no_cache() -> None:
    assert "--no-cache" in RUFF_COMMAND and "--isolated" in RUFF_COMMAND


@pytest.mark.parametrize("output, code, status, count", [
    ("[]", 0, "ok", 0),
    (FINDING, 1, "ok", 1),
    (FINDING, None, "ok", 1),
    ("", 2, "could_not_run", 0),
    ("", None, "could_not_run", 0),
    ("error: Failed to initialize cache", 0, "could_not_run", 0),
    ('[{"code": "F4', 1, "could_not_run", 0),  # killed mid-output
    ("[]", 137, "could_not_run", 0),
    ('{"a": 1}', 0, "could_not_run", 0),
])
def test_lint_run(output: str, code: Optional[int], status: str, count: int) -> None:
    state, findings = lint_run(ContainerOutput(output, code))
    assert (state, len(findings)) == (status, count)
    assert all(f["file_path"] == "a.py" for f in findings)


@pytest.fixture
def repo(db_session: Session) -> Repository:
    user = User(github_id=9801, username="p0-dev")
    db_session.add(user)
    db_session.commit()
    r = Repository(github_repo_id=98010, name="p", full_name="p0-dev/p", owner_id=user.id,
                   clone_url="https://github.com/p0-dev/p.git", webhook_secret="own-secret",
                   enabled_tests=False)
    db_session.add(r)
    db_session.commit()
    return r


def _run_worker(db: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch,
                lint_output: str, cloned: List[Dict[str, Any]]) -> AnalysisJob:
    def clone(**kw: Any) -> bool:
        cloned.append(kw)
        with open(os.path.join(kw["target_dir"], "a.py"), "w") as fh:
            fh.write("import os\n")
        return True

    monkeypatch.setattr(tasks, "shallow_clone_repo", clone)
    monkeypatch.setattr(tasks, "run_container_command", lambda *a, **k: lint_output)
    monkeypatch.setattr(
        tasks, "SessionLocal",
        lambda: Session(bind=db.connection(), join_transaction_mode="create_savepoint"))
    job = AnalysisJob(repository_id=repo.id, commit_sha="a" * 40, branch="main", status="QUEUED")
    db.add(job)
    db.commit()
    tasks.run_analysis({"job_id": job.id})
    db.expire_all()
    stored = db.get(AnalysisJob, job.id)
    assert stored is not None
    return stored


def test_broken_linter_is_reported_not_counted_as_clean(
    db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = _run_worker(db_session, repo, monkeypatch, "", [])
    assert job.metrics["lint_status"] == "could_not_run"
    assert "Lint could not run" in (job.summary or "")
    assert "could not run" in format_pr_comment_body(job, repo, {}, [])


def test_worker_refuses_non_github_clone_url(
    db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo.clone_url = "file:///etc"
    db_session.commit()
    cloned: List[Dict[str, Any]] = []
    job = _run_worker(db_session, repo, monkeypatch, "[]", cloned)
    assert (job.status, cloned) == ("FAILED", [])
    assert "https://github.com/" in (job.error_message or "")


@pytest.mark.parametrize("url, allowed", [
    ("https://github.com/a/b.git", True), ("https://github.com/a/b", True),
    ("file:///etc", False), ("/home/x", False), ("--upload-pack=x", False),
    ("http://github.com/a/b", False), ("https://github.com.evil.test/a/b", False),
    ("https://user@evil.test/a/b", False), ("ssh://git@github.com/a/b", False),
    ("https://github.com/a/b/../../c", False),
])
def test_is_allowed_clone_url(url: str, allowed: bool) -> None:
    assert is_allowed_clone_url(url) is allowed


# ---------------------------------------------------------------- symlinks

def test_no_scanner_follows_symlinks(tmp_path: Any) -> None:
    host = tmp_path / "host.py"
    host.write_text("pass" + "word = 'Xk9#mQ2vL7pRw4zT'\ndef host_only():\n"
                    + "    if 1: pass\n" * 12)
    repo = tmp_path / "repo"
    repo.mkdir()
    os.symlink(host, repo / "innocent.py")
    os.symlink(host, repo / "package.json")
    os.symlink(tmp_path, repo / "linked_dir")
    assert scan_directory_for_secrets(str(repo)) == []
    assert scan_file_for_secrets(str(repo / "innocent.py"), "innocent.py") == []
    assert calculate_python_complexity(str(repo)) == (1.0, 1, [])
    assert detect_languages(str(repo)) == set()


# ---------------------------------------------------------------- exact commit

def _git(cwd: Any, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def origin(tmp_path: Any) -> Dict[str, Any]:
    src = tmp_path / "origin"
    src.mkdir()
    _git(src, "init", "-q", "-b", "main")
    shas = []
    for text in ("one\n", "one\ntwo\n", "one\ntwo\nthree\n"):
        (src / "v.txt").write_text(text)
        _git(src, "add", ".")
        _git(src, "commit", "-qm", "c")
        shas.append(_git(src, "rev-parse", "HEAD"))
    # a pull request head from a fork: reachable only through refs/pull/7/head
    _git(src, "checkout", "-qb", "tmp")
    (src / "fork.txt").write_text("fork\n")
    _git(src, "add", ".")
    _git(src, "commit", "-qm", "fork")
    fork = _git(src, "rev-parse", "HEAD")
    _git(src, "update-ref", "refs/pull/7/head", fork)
    _git(src, "checkout", "-q", "main")
    _git(src, "branch", "-qD", "tmp")
    return {"url": f"file://{src}", "shas": shas, "fork": fork}


def test_clone_checks_out_the_requested_commit_with_its_parent(
    tmp_path: Any, origin: Dict[str, Any]
) -> None:
    target = tmp_path / "a"
    target.mkdir()
    wanted = origin["shas"][1]
    assert shallow_clone_repo(origin["url"], "main", wanted, str(target)) is True
    assert _git(target, "rev-parse", "HEAD") == wanted
    assert calculate_diff_metrics(str(target))["lines_added"] == 1


def test_clone_fetches_fork_pull_request_head(tmp_path: Any, origin: Dict[str, Any]) -> None:
    target = tmp_path / "pr"
    target.mkdir()
    assert shallow_clone_repo(origin["url"], "fork-branch", origin["fork"], str(target),
                              pr_number=7) is True
    assert _git(target, "rev-parse", "HEAD") == origin["fork"]


@pytest.mark.parametrize("sha", ["f" * 40, "main", "--upload-pack=x"])
def test_clone_never_falls_back_to_another_commit(
    tmp_path: Any, origin: Dict[str, Any], sha: str
) -> None:
    target = tmp_path / "x"
    target.mkdir()
    assert shallow_clone_repo(origin["url"], "main", sha, str(target)) is False


# ---------------------------------------------------------------- webhooks

def _hook(client: TestClient, key: str, full_name: str, event: str = "push",
          url: str = "https://github.com/x/y.git") -> Any:
    payload: Dict[str, Any] = {"ref": "refs/heads/main", "after": "b" * 40}
    if full_name:
        payload["repository"] = {"id": 4242, "full_name": full_name, "name": "y",
                                 "clone_url": url}
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(key.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/api/webhooks/github", content=body,
                       headers={"X-GitHub-Event": event, "X-Hub-Signature-256": sig})


def test_global_secret_opens_nothing(
    client: TestClient, db_session: Session, repo: Repository
) -> None:
    assert _hook(client, GLOBAL, repo.full_name).status_code == 401
    assert _hook(client, GLOBAL, "evil/new", url="file:///etc").status_code == 401
    assert _hook(client, GLOBAL, "evil/new", event="ping").status_code == 401
    assert _hook(client, GLOBAL, "", event="push").status_code == 401
    assert db_session.query(Repository).count() == 1
    assert db_session.query(AnalysisJob).count() == 0
    assert _hook(client, "own-secret", repo.full_name).status_code == 202


def test_disconnected_repository_is_not_analysed(
    client: TestClient, db_session: Session, repo: Repository
) -> None:
    repo.is_active = False
    db_session.commit()
    resp = _hook(client, "own-secret", repo.full_name)
    assert (resp.status_code, resp.json()["status"]) == (200, "ignored")
    assert db_session.query(AnalysisJob).count() == 0


# ---------------------------------------------------------------- OAuth state, OpenAPI

def test_login_binds_state_to_the_browser(client: TestClient) -> None:
    resp = client.get("/auth/github/login", follow_redirects=False)
    state = parse_qs(urlparse(resp.headers["location"]).query)["state"][0]
    cookie = resp.headers["set-cookie"].lower()
    assert f"web2lab_oauth_state={state}".lower() in cookie
    assert "httponly" in cookie and "samesite=lax" in cookie


@pytest.mark.parametrize("cookie", [None, "someone-elses-state"])
def test_callback_rejects_state_from_another_browser(
    client: TestClient, db_session: Session, cookie: Optional[str]
) -> None:
    resp = client.get("/auth/github/login", follow_redirects=False)
    state = parse_qs(urlparse(resp.headers["location"]).query)["state"][0]
    client.cookies.clear()
    if cookie:
        client.cookies.set("web2lab_oauth_state", cookie)
    resp = client.get(f"/auth/github/callback?code=c&state={state}", follow_redirects=False)
    assert resp.status_code == 400
    assert "Invalid or expired OAuth state" in resp.json()["detail"]


def test_openapi_is_hidden_without_debug() -> None:
    code = ("from fastapi.testclient import TestClient\nfrom app.main import app\n"
            "assert TestClient(app).get('/openapi.json').status_code == 404\n")
    env = {**os.environ, "APP_DEBUG": "false"}
    run = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


# ---------------------------------------------------------------- audit

def test_audit_that_never_ran_is_not_shown_as_clean(
    db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = _run_worker(db_session, repo, monkeypatch, "[]", [])
    assert job.metrics["audit_status"] == "not_run"
    assert _badge_content("vulnerabilities", job)[1] == "not run"
    assert "| **Vulnerabilities** | not run |" in format_pr_comment_body(job, repo, {}, [])
