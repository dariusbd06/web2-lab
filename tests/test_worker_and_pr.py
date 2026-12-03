"""Stage 4: worker pipeline, cancellation, error classification and PR comments."""
import json
import os
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional

import docker.errors
import httpx
import pytest
from sqlalchemy.orm import Session

import app.worker.tasks as tasks
from app.analyzer import sandbox
from app.models.analysis import AnalysisFinding, AnalysisJob
from app.models.repository import Repository
from app.models.user import User
from app.services import pr_commenter
from app.services.analytics import compute_commit_comparison
from app.worker import queue
from app.worker.queue import TransientInfrastructureError
from app.worker.redis import is_job_cancelled, mark_job_cancelled

# Built at runtime so no token-shaped literal sits in the repository.
RAW_SECRET = "ghp_" + "Zx9Qw8Er7Ty6Ui5Op4As3Df2Gh1Jk0LmNb"

RUFF_JSON = json.dumps([
    {
        "code": "F401",
        "filename": "app.py",
        "location": {"row": 1, "column": 1},
        "message": "`os` imported but unused",
    },
    {
        "code": "E501",
        "filename": "app.py",
        "location": {"row": 3, "column": 100},
        "message": "Line too long",
    },
])


# ---------------------------------------------------------------- fixtures

@pytest.fixture
def owner(db_session: Session) -> User:
    user = User(github_id=4242, username="dev-worker", github_access_token="gho_test_token")
    db_session.add(user)
    db_session.commit()
    return user


@pytest.fixture
def repo(db_session: Session, owner: User) -> Repository:
    r = Repository(
        github_repo_id=98765,
        name="lab",
        full_name="dev-worker/lab",
        owner_id=owner.id,
        clone_url="https://github.com/dev-worker/lab.git",
        enabled_tests=False,  # D-008 test runs are covered in test_commit_events_and_test_runs.py
    )
    db_session.add(r)
    db_session.commit()
    return r


def make_job(
    db: Session, repo: Repository, pr_number: Optional[int] = None, **kw: Any
) -> AnalysisJob:
    job = AnalysisJob(
        repository_id=repo.id,
        commit_sha=kw.pop("commit_sha", "b" * 40),
        branch="feature/x",
        pr_number=pr_number,
        status="QUEUED",
        **kw,
    )
    db.add(job)
    db.commit()
    return job


WORKSPACE_FILES = {
    "app.py": "import os\n\n\ndef hello():\n    return 'hi'\n",
    "config.py": f'TOKEN = "{RAW_SECRET}"\n',
}


@pytest.fixture
def pipeline(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    """Wire run_analysis to the test DB, a fake clone, a fake container and a PR spy."""
    state: Dict[str, Any] = {"container_calls": [], "pr_calls": [], "on_container": None}

    # The worker gets its own session on the test connection. create_savepoint keeps
    # its commit/rollback/close inside a SAVEPOINT, so the fixture rollback still isolates.
    def worker_session() -> Session:
        return Session(bind=db_session.connection(), join_transaction_mode="create_savepoint")

    monkeypatch.setattr(tasks, "SessionLocal", worker_session)

    def fake_clone(clone_url: str, branch: str, commit_sha: str, target_dir: str,
                   timeout: int = 30, pr_number: Optional[int] = None) -> bool:
        for name, content in WORKSPACE_FILES.items():
            with open(os.path.join(target_dir, name), "w") as fh:
                fh.write(content)
        return True

    monkeypatch.setattr(tasks, "shallow_clone_repo", fake_clone)

    def fake_container(job: AnalysisJob, db: Session, workspace_dir: str,
                       command: List[str]) -> Optional[str]:
        state["container_calls"].append(command)
        hook: Optional[Callable[[AnalysisJob], Optional[str]]] = state["on_container"]
        return hook(job) if hook else RUFF_JSON

    monkeypatch.setattr(tasks, "run_container_command", fake_container)

    def spy_pr(**kwargs: Any) -> int:
        state["pr_calls"].append(kwargs)
        return 1

    monkeypatch.setattr(tasks, "post_or_update_pr_comment", spy_pr)
    return state


# ---------------------------------------------------------------- pipeline

def test_full_pipeline_queued_running_completed(
    db_session: Session, repo: Repository, pipeline: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    job = make_job(db_session, repo, pr_number=7)
    assert job.status == "QUEUED"

    seen_status: List[str] = []
    real_heartbeat = tasks.record_worker_heartbeat

    def heartbeat_spy(worker_id: str, job_id: int, ttl: int = 30) -> None:
        db_session.expire_all()
        seen_status.append(db_session.get(AnalysisJob, job_id).status)  # type: ignore[union-attr]
        real_heartbeat(worker_id, job_id, ttl)

    monkeypatch.setattr(tasks, "record_worker_heartbeat", heartbeat_spy)

    result = tasks.run_analysis({"job_id": job.id})

    assert result["status"] == "completed"
    assert seen_status and set(seen_status) == {"RUNNING"}
    db_session.expire_all()
    job = db_session.get(AnalysisJob, job.id)
    assert job is not None
    assert job.status == "COMPLETED"
    assert job.started_at is not None and job.completed_at is not None

    # Metrics persisted, including the comparison block
    assert job.metrics is not None
    assert job.metrics["lint_count"] == 2
    assert job.metrics["secrets_count"] == 1
    assert job.metrics["languages"] == ["python"]
    assert job.metrics["comparison"]["has_previous"] is False
    # 100 - 2 lint - 30 secret
    assert job.score == pytest.approx(68.0)

    categories = sorted(f.category for f in job.findings)
    assert categories == ["lint", "lint", "secret"]
    secret = next(f for f in job.findings if f.category == "secret")
    assert secret.secret_hash and len(secret.secret_hash) == 8
    for f in job.findings:
        assert RAW_SECRET not in f.message
        assert RAW_SECRET not in json.dumps(f.details or {})

    assert pipeline["container_calls"] == [tasks.RUFF_COMMAND]
    assert len(pipeline["pr_calls"]) == 1
    assert pipeline["pr_calls"][0]["access_token"] == "gho_test_token"


def test_second_run_compares_with_previous_completed_job(
    db_session: Session, repo: Repository, pipeline: Dict[str, Any]
) -> None:
    first = make_job(db_session, repo, commit_sha="1" * 40)
    tasks.run_analysis({"job_id": first.id})

    pipeline["on_container"] = lambda job: "[]"  # lint issues fixed
    second = make_job(db_session, repo, commit_sha="2" * 40)
    tasks.run_analysis({"job_id": second.id})

    db_session.expire_all()
    second = db_session.get(AnalysisJob, second.id)
    assert second is not None and second.metrics is not None
    comparison = second.metrics["comparison"]
    assert comparison["has_previous"] is True
    assert comparison["lint_issues_delta"] == -2
    assert comparison["score_delta"] == pytest.approx(2.0)
    assert comparison["resolved_findings_count"] == 2


def test_per_repo_check_toggles_disable_checks(
    db_session: Session, repo: Repository, pipeline: Dict[str, Any]
) -> None:
    repo.enabled_lint = False
    repo.enabled_secrets = False
    repo.enabled_complexity = False
    db_session.commit()
    job = make_job(db_session, repo)

    result = tasks.run_analysis({"job_id": job.id})

    assert result["status"] == "completed"
    assert pipeline["container_calls"] == []  # no lint container started
    db_session.expire_all()
    job = db_session.get(AnalysisJob, job.id)
    assert job is not None and job.metrics is not None
    assert job.findings == []
    assert job.metrics["lint_count"] == 0
    assert job.metrics["secrets_count"] == 0
    assert job.score == pytest.approx(100.0)


def test_no_pr_number_means_no_pr_comment(
    db_session: Session, repo: Repository, pipeline: Dict[str, Any]
) -> None:
    job = make_job(db_session, repo, pr_number=None)
    tasks.run_analysis({"job_id": job.id})
    assert pipeline["pr_calls"] == []


# ---------------------------------------------------------------- cancellation

def test_cancel_before_start(
    db_session: Session, repo: Repository, pipeline: Dict[str, Any]
) -> None:
    job = make_job(db_session, repo, pr_number=3)
    mark_job_cancelled(job.id)

    result = tasks.run_analysis({"job_id": job.id})

    assert result["status"] == "cancelled"
    db_session.expire_all()
    assert db_session.get(AnalysisJob, job.id).status == "CANCELLED"  # type: ignore[union-attr]
    assert pipeline["container_calls"] == []
    assert pipeline["pr_calls"] == []


def test_cancel_mid_execution_container_killed(
    db_session: Session, repo: Repository, pipeline: Dict[str, Any]
) -> None:
    """A newer push cancels while the container runs: run_container_command returns None."""
    job = make_job(db_session, repo, pr_number=9)

    def cancel_during_container(j: AnalysisJob) -> Optional[str]:
        mark_job_cancelled(j.id)
        return None

    pipeline["on_container"] = cancel_during_container

    result = tasks.run_analysis({"job_id": job.id})

    assert result["status"] == "cancelled"
    db_session.expire_all()
    job = db_session.get(AnalysisJob, job.id)
    assert job is not None
    assert job.status == "CANCELLED"
    assert job.findings == []
    assert pipeline["pr_calls"] == []


def test_cancel_after_container_before_completion(
    db_session: Session, repo: Repository, pipeline: Dict[str, Any]
) -> None:
    """Cancellation flagged after lint finished still wins over COMPLETED."""
    job = make_job(db_session, repo, pr_number=9)

    def cancel_after_output(j: AnalysisJob) -> Optional[str]:
        mark_job_cancelled(j.id)
        return RUFF_JSON

    pipeline["on_container"] = cancel_after_output

    result = tasks.run_analysis({"job_id": job.id})

    assert result["status"] == "cancelled"
    db_session.expire_all()
    job = db_session.get(AnalysisJob, job.id)
    assert job is not None
    assert job.status == "CANCELLED"
    assert job.score is None
    assert job.findings == []
    assert pipeline["pr_calls"] == []


# ---------------------------------------------------------------- error classification

def test_transient_error_is_reraised_for_retry(
    db_session: Session, repo: Repository, pipeline: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tasks, "transient_retries_remaining", lambda: True)
    job = make_job(db_session, repo, pr_number=1)

    def docker_down(j: AnalysisJob) -> Optional[str]:
        raise TransientInfrastructureError("Docker daemon unreachable")

    pipeline["on_container"] = docker_down

    with pytest.raises(TransientInfrastructureError):
        tasks.run_analysis({"job_id": job.id})

    db_session.expire_all()
    job = db_session.get(AnalysisJob, job.id)
    assert job is not None
    assert job.status == "QUEUED"  # back in line for the RQ retry
    assert "Docker daemon unreachable" in (job.error_message or "")
    assert job.findings == []
    assert pipeline["pr_calls"] == []


def test_transient_error_on_final_attempt_marks_failed(
    db_session: Session, repo: Repository, pipeline: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tasks, "transient_retries_remaining", lambda: False)
    job = make_job(db_session, repo, pr_number=1)

    def docker_down(j: AnalysisJob) -> Optional[str]:
        raise TransientInfrastructureError("Docker daemon unreachable")

    pipeline["on_container"] = docker_down

    with pytest.raises(TransientInfrastructureError):
        tasks.run_analysis({"job_id": job.id})

    db_session.expire_all()
    job = db_session.get(AnalysisJob, job.id)
    assert job is not None
    assert job.status == "FAILED"
    assert job.completed_at is not None
    assert "Docker daemon unreachable" in (job.error_message or "")


@pytest.mark.parametrize(
    "current_job,expected",
    [(None, False), (SimpleNamespace(retries_left=None), False),
     (SimpleNamespace(retries_left=0), False), (SimpleNamespace(retries_left=2), True)],
)
def test_transient_retries_remaining_reads_rq_job(
    monkeypatch: pytest.MonkeyPatch, current_job: Any, expected: bool
) -> None:
    monkeypatch.setattr(queue, "get_current_job", lambda: current_job)
    assert queue.transient_retries_remaining() is expected


def test_rq_queue_uses_binary_redis_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(queue, "get_redis_client", lambda: object())  # "real" Redis mode
    q = queue.get_rq_queue("analysis")
    assert q is not None
    assert q.connection.get_connection_kwargs().get("decode_responses", False) is False


def test_code_error_marks_failed_without_retry(
    db_session: Session, repo: Repository, pipeline: Dict[str, Any]
) -> None:
    job = make_job(db_session, repo, pr_number=1)

    def broken_output(j: AnalysisJob) -> Optional[str]:
        raise ValueError("unexpected analyzer output")

    pipeline["on_container"] = broken_output

    result = tasks.run_analysis({"job_id": job.id})  # does not raise -> RQ will not retry

    assert result["status"] == "failed"
    db_session.expire_all()
    job = db_session.get(AnalysisJob, job.id)
    assert job is not None
    assert job.status == "FAILED"
    assert job.error_message == "unexpected analyzer output"
    assert job.completed_at is not None
    assert pipeline["pr_calls"] == []


def test_clone_failure_marks_failed_without_retry(
    db_session: Session, repo: Repository, pipeline: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tasks, "shallow_clone_repo", lambda **kw: False)
    job = make_job(db_session, repo)

    result = tasks.run_analysis({"job_id": job.id})

    assert result["status"] == "failed"
    db_session.expire_all()
    job = db_session.get(AnalysisJob, job.id)
    assert job is not None and job.status == "FAILED"
    assert "Failed to clone branch 'feature/x'" in (job.error_message or "")


def test_missing_job_id_raises() -> None:
    with pytest.raises(ValueError):
        tasks.run_analysis({})


class _FakeContainer:
    def __init__(self, status_after_reload: str = "exited", logs: bytes = b"[]") -> None:
        self.id = "c0ffee"
        self.status = "created"
        self._after = status_after_reload
        self._logs = logs
        self.killed = False
        self.removed = False

    def start(self) -> None:
        self.status = "running"

    def reload(self) -> None:
        self.status = self._after

    def kill(self) -> None:
        self.killed = True

    def logs(self, stdout: bool = True, stderr: bool = False) -> bytes:
        return self._logs

    def remove(self, force: bool = False) -> None:
        self.removed = True


class _FakeDocker:
    def __init__(self, container: _FakeContainer) -> None:
        self.created_with: Dict[str, Any] = {}
        outer = self

        class _Containers:
            def create(self, **config: Any) -> _FakeContainer:
                outer.created_with = config
                return container

        self.containers = _Containers()


def test_run_container_command_uses_isolated_config_and_returns_logs(
    db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    job = make_job(db_session, repo)
    container = _FakeContainer(logs=RUFF_JSON.encode())
    fake = _FakeDocker(container)
    monkeypatch.setattr(docker, "from_env", lambda: fake)

    logs = sandbox.run_container_command(job, db_session, str(tmp_path), tasks.RUFF_COMMAND)

    assert logs == RUFF_JSON
    assert fake.created_with["network_disabled"] is True
    assert fake.created_with["cap_drop"] == ["ALL"]
    assert job.container_id == "c0ffee"
    assert container.removed is True


def test_run_container_command_kills_on_cancel(
    db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    job = make_job(db_session, repo)
    container = _FakeContainer(status_after_reload="running")
    monkeypatch.setattr(docker, "from_env", lambda: _FakeDocker(container))
    mark_job_cancelled(job.id)

    assert sandbox.run_container_command(job, db_session, str(tmp_path), ["true"]) is None
    assert container.killed is True
    assert container.removed is True
    assert is_job_cancelled(job.id)


def test_docker_errors_are_classified_transient(
    db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    job = make_job(db_session, repo)

    def daemon_down() -> Any:
        raise docker.errors.DockerException("Error while fetching server API version")

    monkeypatch.setattr(docker, "from_env", daemon_down)

    with pytest.raises(TransientInfrastructureError):
        sandbox.run_container_command(job, db_session, str(tmp_path), ["true"])


# ---------------------------------------------------------------- PR comments

def _secret_finding(job: AnalysisJob) -> AnalysisFinding:
    from app.analyzer.secrets import scan_text_for_secrets

    [raw] = scan_text_for_secrets(f'TOKEN = "{RAW_SECRET}"\n', "config.py")
    return AnalysisFinding(
        job_id=job.id,
        tool_name=raw["tool_name"],
        category=raw["category"],
        severity=raw["severity"],
        file_path=raw["file_path"],
        line_number=raw["line_number"],
        rule_id=raw["rule_id"],
        message=raw["message"],
        secret_hash=raw["secret_hash"],
        details=raw["details"],
    )


@pytest.fixture
def github_api(monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    """Route pr_commenter's httpx.Client to a MockTransport that records requests."""
    state: Dict[str, Any] = {"requests": [], "existing": []}
    real_client = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        if request.method == "GET":
            return httpx.Response(200, json=state["existing"])
        if request.method == "POST":
            return httpx.Response(201, json={"id": 555})
        if request.method == "PATCH":
            return httpx.Response(200, json={"id": 777})
        return httpx.Response(405)

    def client_factory(**kwargs: Any) -> httpx.Client:
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(pr_commenter.httpx, "Client", client_factory)
    return state


def _completed_job(db_session: Session, repo: Repository) -> AnalysisJob:
    job = make_job(db_session, repo, pr_number=12)
    job.status = "COMPLETED"
    job.score = 68.0
    job.metrics = {
        "lint_count": 2,
        "tests": {"passed": 4, "failed": 0},
        "complexity": {"avg": 2.5, "max": 6},
        "audit": {"critical": 0, "high": 1},
    }
    db_session.commit()
    return job


def test_pr_comment_body_never_contains_raw_secret(
    db_session: Session, repo: Repository
) -> None:
    job = _completed_job(db_session, repo)
    finding = _secret_finding(job)
    comparison = compute_commit_comparison(job, None)

    body = pr_commenter.format_pr_comment_body(job, repo, comparison, [finding])

    assert RAW_SECRET not in body
    assert RAW_SECRET[4:] not in body
    assert finding.secret_hash and f"`{finding.secret_hash}`" in body
    assert body.startswith(pr_commenter.COMMENT_MARKER)
    assert "**68.0/100**" in body
    assert "Security Alert: Secrets Detected" in body
    assert "`config.py`" in body


def test_pr_comment_body_without_secrets_and_with_delta(
    db_session: Session, repo: Repository
) -> None:
    job = _completed_job(db_session, repo)
    comparison = {"has_previous": True, "score_delta": 4.5, "lint_issues_delta": -3,
                  "tests_failed_delta": 0, "avg_complexity_delta": -0.25}

    body = pr_commenter.format_pr_comment_body(job, repo, comparison, [])

    assert "No exposed credentials detected" in body
    assert "(+4.5)" in body
    assert "| -3 |" in body
    assert "-0.25" in body


def test_pr_comment_posts_new_comment(
    db_session: Session, repo: Repository, github_api: Dict[str, Any]
) -> None:
    job = _completed_job(db_session, repo)
    finding = _secret_finding(job)

    comment_id = pr_commenter.post_or_update_pr_comment(
        job, repo, compute_commit_comparison(job, None), [finding], access_token="gho_test_token"
    )

    assert comment_id == 555
    methods = [r.method for r in github_api["requests"]]
    assert methods == ["GET", "POST"]
    post = github_api["requests"][1]
    assert post.url.path == "/repos/dev-worker/lab/issues/12/comments"
    assert post.headers["Authorization"] == "Bearer gho_test_token"
    sent_body = json.loads(post.content)["body"]
    assert RAW_SECRET not in sent_body
    assert finding.secret_hash in sent_body


def test_pr_comment_updates_existing_bot_comment(
    db_session: Session, repo: Repository, github_api: Dict[str, Any]
) -> None:
    github_api["existing"] = [
        {"id": 1, "body": "LGTM from a human"},
        {"id": 777, "body": f"{pr_commenter.COMMENT_MARKER}\nold review"},
    ]
    job = _completed_job(db_session, repo)

    comment_id = pr_commenter.post_or_update_pr_comment(
        job, repo, compute_commit_comparison(job, None), [], access_token="gho_test_token"
    )

    assert comment_id == 777
    methods = [r.method for r in github_api["requests"]]
    assert methods == ["GET", "PATCH"]
    assert github_api["requests"][1].url.path == "/repos/dev-worker/lab/issues/comments/777"


def test_pr_comments_disabled_suppresses_api_call(
    db_session: Session, repo: Repository, github_api: Dict[str, Any]
) -> None:
    repo.enabled_pr_comments = False
    db_session.commit()
    job = _completed_job(db_session, repo)

    result = pr_commenter.post_or_update_pr_comment(
        job, repo, compute_commit_comparison(job, None), [], access_token="gho_test_token"
    )

    assert result is None
    assert github_api["requests"] == []


def test_pr_comment_skipped_without_token_or_pr(
    db_session: Session, repo: Repository, github_api: Dict[str, Any]
) -> None:
    job = _completed_job(db_session, repo)
    comparison = compute_commit_comparison(job, None)

    assert pr_commenter.post_or_update_pr_comment(job, repo, comparison, [], None) is None
    job.pr_number = None
    assert pr_commenter.post_or_update_pr_comment(job, repo, comparison, [], "gho_x") is None
    assert github_api["requests"] == []


def test_pr_comment_api_failure_returns_none(
    db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_client = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[])
        return httpx.Response(403, json={"message": "Resource not accessible"})

    monkeypatch.setattr(
        pr_commenter.httpx, "Client",
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
    )
    job = _completed_job(db_session, repo)

    assert pr_commenter.post_or_update_pr_comment(
        job, repo, compute_commit_comparison(job, None), [], access_token="gho_test_token"
    ) is None


def test_worker_end_to_end_pr_comment_has_no_raw_secret(
    db_session: Session, repo: Repository, pipeline: Dict[str, Any],
    github_api: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real pr_commenter inside the worker: the body GitHub receives holds only the hash."""
    monkeypatch.setattr(tasks, "post_or_update_pr_comment", pr_commenter.post_or_update_pr_comment)
    job = make_job(db_session, repo, pr_number=21)

    assert tasks.run_analysis({"job_id": job.id})["status"] == "completed"

    posts = [r for r in github_api["requests"] if r.method == "POST"]
    assert len(posts) == 1
    sent = json.loads(posts[0].content)["body"]
    assert RAW_SECRET not in sent
    assert "Secrets Detected" in sent


def test_worker_respects_disabled_pr_comments(
    db_session: Session, repo: Repository, pipeline: Dict[str, Any],
    github_api: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tasks, "post_or_update_pr_comment", pr_commenter.post_or_update_pr_comment)
    repo.enabled_pr_comments = False
    db_session.commit()
    job = make_job(db_session, repo, pr_number=21)

    assert tasks.run_analysis({"job_id": job.id})["status"] == "completed"
    assert github_api["requests"] == []
