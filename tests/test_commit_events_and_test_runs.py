"""D-006 CommitEvent from push webhooks; D-008 test execution inside the container."""
import hashlib
import hmac
import json
import os
from typing import Any, Dict, List, Optional

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.worker.tasks as tasks
from app.analyzer.checks import parse_test_output
from app.models.analysis import AnalysisJob
from app.models.commit_event import CommitEvent
from app.models.repository import Repository
from app.models.user import User

SECRET = "test_global_secret_123"


def signed_push(client: TestClient, payload: Dict[str, Any], delivery: str) -> Any:
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    return client.post(
        "/api/webhooks/github",
        content=body,
        headers={"Content-Type": "application/json", "X-GitHub-Event": "push",
                 "X-Hub-Signature-256": sig, "X-GitHub-Delivery": delivery},
    )


@pytest.fixture
def repo(db_session: Session) -> Repository:
    user = User(github_id=7501, username="pusher")
    db_session.add(user)
    db_session.commit()
    r = Repository(github_repo_id=75010, name="w", full_name="pusher/w", owner_id=user.id,
                   clone_url="https://github.com/pusher/w.git", webhook_secret=SECRET)
    db_session.add(r)
    db_session.commit()
    return r


def push_payload(commits: List[Dict[str, str]], after: str) -> Dict[str, Any]:
    return {
        "ref": "refs/heads/main",
        "after": after,
        "repository": {"id": 75010, "full_name": "pusher/w", "name": "w"},
        "commits": commits,
    }


def test_push_records_commit_events_deduplicated(
    client: TestClient, db_session: Session, repo: Repository
) -> None:
    c1 = {"id": "1" * 40, "timestamp": "2026-11-30T10:00:00+02:00"}
    c2 = {"id": "2" * 40, "timestamp": "2026-11-30T11:30:00Z"}
    assert signed_push(client, push_payload([c1, c2], "2" * 40), "d-ce-1").status_code == 202

    c3 = {"id": "3" * 40, "timestamp": "2026-12-01T09:00:00+00:00"}
    # c2 arrives again (e.g. pushed to another branch): stored once
    assert signed_push(client, push_payload([c2, c3], "3" * 40), "d-ce-2").status_code == 202

    events = (db_session.query(CommitEvent).filter(CommitEvent.repository_id == repo.id)
              .order_by(CommitEvent.committed_at).all())
    assert [e.commit_sha[0] for e in events] == ["1", "2", "3"]
    first = events[0].committed_at
    assert (first.hour, first.minute) == (8, 0)  # stored in UTC


def test_push_with_malformed_commit_entries_is_still_accepted(
    client: TestClient, db_session: Session, repo: Repository
) -> None:
    bad = [{"id": "4" * 40, "timestamp": "not-a-date"}, {"timestamp": "2026-11-30T10:00:00Z"}]
    assert signed_push(client, push_payload(bad, "4" * 40), "d-ce-3").status_code == 202
    assert db_session.query(CommitEvent).count() == 0


# ---------------------------------------------------------------- test output parsing

@pytest.mark.parametrize(
    "output,expected",
    [
        ("....F\n=== 1 failed, 4 passed in 0.12s ===\n", (4, 1, 5)),
        ("3 passed in 0.01s\n", (3, 0, 3)),
        ("== 2 passed, 1 error in 0.30s ==\n", (2, 1, 3)),
        ("no tests ran in 0.01s\n", (0, 0, 0)),
        ("Tests:       1 failed, 3 passed, 4 total\n", (3, 1, 4)),
        ("  5 passing (20ms)\n  2 failing\n", (5, 2, 7)),
        ("# tests 6\n# pass 6\n# fail 0\n", (6, 0, 6)),
        ("OK (5 tests, 10 assertions)\n", (5, 0, 5)),
        ("Tests: 7, Assertions: 9, Failures: 1, Errors: 1.\n", (5, 2, 7)),
        ('Error: no test specified\nnpm ERR! Test failed.\n', (0, 0, 0)),
        ("", (0, 0, 0)),
    ],
)
def test_parse_test_output(output: str, expected: tuple) -> None:
    result = parse_test_output(output)
    assert (result["passed"], result["failed"], result["total"]) == expected


# ---------------------------------------------------------------- worker runs tests in container

def _run_worker(db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch,
                files: Dict[str, str], outputs: Dict[str, str]) -> List[List[str]]:
    calls: List[List[str]] = []
    monkeypatch.setattr(
        tasks, "SessionLocal",
        lambda: Session(bind=db_session.connection(), join_transaction_mode="create_savepoint"),
    )

    def fake_clone(**kw: Any) -> bool:
        for name, content in files.items():
            with open(os.path.join(kw["target_dir"], name), "w") as fh:
                fh.write(content)
        return True

    def fake_container(job: AnalysisJob, db: Session, workspace_dir: str,
                       command: List[str]) -> Optional[str]:
        calls.append(command)
        joined = " ".join(command)
        for key, out in outputs.items():
            if key in joined:
                return out
        return ""

    monkeypatch.setattr(tasks, "shallow_clone_repo", fake_clone)
    monkeypatch.setattr(tasks, "run_container_command", fake_container)
    job = AnalysisJob(repository_id=repo.id, commit_sha="f" * 40, branch="main", status="QUEUED")
    db_session.add(job)
    db_session.commit()
    assert tasks.run_analysis({"job_id": job.id})["status"] == "completed"
    db_session.expire_all()
    stored = db_session.get(AnalysisJob, job.id)
    assert stored is not None
    calls.append(["__metrics__", json.dumps(stored.metrics["tests"])])  # type: ignore[index]
    return calls


def test_worker_runs_pytest_in_container_and_stores_counts(
    db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _run_worker(db_session, repo, monkeypatch,
                        {"test_app.py": "def test_ok():\n    assert True\n"},
                        {"pytest": "=== 1 failed, 4 passed in 0.2s ===", "ruff": "[]"})
    commands = [" ".join(c) for c in calls[:-1]]
    assert any("pytest" in c for c in commands)
    assert json.loads(calls[-1][1]) == {"passed": 4, "failed": 1, "total": 5}


def test_worker_runs_npm_test_for_javascript(
    db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _run_worker(db_session, repo, monkeypatch,
                        {"package.json": '{"scripts": {"test": "jest"}}', "index.js": "1;\n"},
                        {"npm test": "Tests:       2 passed, 2 total"})
    commands = [" ".join(c) for c in calls[:-1]]
    assert any("npm test --ignore-scripts" in c for c in commands)
    assert json.loads(calls[-1][1]) == {"passed": 2, "failed": 0, "total": 2}


def test_tests_disabled_runs_no_test_container_and_total_zero(
    db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo.enabled_tests = False
    db_session.commit()
    calls = _run_worker(db_session, repo, monkeypatch,
                        {"test_app.py": "def test_ok():\n    assert True\n"}, {"ruff": "[]"})
    assert not any("pytest" in " ".join(c) for c in calls[:-1])
    assert json.loads(calls[-1][1]) == {"passed": 0, "failed": 0, "total": 0}
