"""D-010/D-011: secrets in test files, tests that could not run. D-012: dependency install."""
import json
import os
from typing import Any, Dict, List, Optional

import pytest
from sqlalchemy.orm import Session

import app.worker.tasks as tasks
import docker
from app.analyzer import deps, sandbox
from app.analyzer.checks import classify_test_run
from app.analyzer.secrets import is_test_file, scan_text_for_secrets
from app.models.analysis import AnalysisFinding, AnalysisJob
from app.models.repository import Repository
from app.models.user import User
from app.services.badges import _badge_content
from app.services.pr_commenter import format_pr_comment_body
from app.services.risk import compute_repo_risk

# Built at runtime so this file adds no counted finding of its own
GENERIC = "pass" + 'word = "' + "Xk9#mQ2$vL7pRw4z" + '"\n'
TOKEN = "ghp_" + "Zx9Qw8Er7Ty6Ui5Op4As3Df2Gh1Jk0LmNb"


@pytest.mark.parametrize("path, expected", [
    ("tests/test_a.py", True), ("pkg/test/helpers.py", True), ("web/__tests__/a.js", True),
    ("test_a.py", True), ("a_test.py", True), ("a.test.ts", True), ("a.spec.jsx", True),
    ("src/UserTest.php", True), ("app/auth/router.py", False), ("contest/a.py", False),
    ("latest.py", False), ("testing/settings.py", False), ("app/attest.py", False),
])
def test_is_test_file(path: str, expected: bool) -> None:
    assert is_test_file(path) is expected


def test_generic_secret_in_test_file_is_listed_but_informational() -> None:
    [finding] = scan_text_for_secrets(GENERIC, "tests/test_login.py")
    assert finding["details"]["in_test_file"] is True
    assert finding["severity"] == "info"
    assert "in test file" in finding["message"]
    assert finding["secret_hash"]
    [normal] = scan_text_for_secrets(GENERIC, "app/login.py")
    assert normal["severity"] == "critical"
    assert not normal["details"].get("in_test_file")


def test_recognised_token_in_test_file_still_counts() -> None:
    findings = scan_text_for_secrets(f'x = "{TOKEN}"\n', "tests/test_gh.py")
    assert [f["severity"] for f in findings] == ["critical"]


@pytest.mark.parametrize("output, total, status", [
    ("3 passed in 0.1s", 3, "ok"),
    ("no tests ran in 0.01s", 0, "none"),
    ("Error: no test specified", 0, "none"),
    ('npm error Missing script: "test"', 0, "none"),
    ("ImportError while loading conftest '/workspace/tests/conftest.py'.", 0, "could_not_run"),
    ("!!! Interrupted: 2 errors during collection !!!\n2 errors in 0.2s", 2, "could_not_run"),
    ("", 0, "could_not_run"),
])
def test_classify_test_run(output: str, total: int, status: str) -> None:
    assert classify_test_run(output, {"passed": total, "failed": 0, "total": total}) == status


def _write(directory: Any, name: str, content: str) -> None:
    (directory / name).write_text(content)


def test_requirements_keep_only_plain_index_packages(tmp_path: Any) -> None:
    _write(tmp_path, "requirements.txt",
           "# c\nfastapi>=0.115.0\nuvicorn[standard]>=0.30  # web\n\n"
           "tomli==2.0.1; python_version < '3.11'\n")
    text = deps.python_requirements(str(tmp_path))
    assert text is not None
    assert text.splitlines() == [
        "fastapi>=0.115.0", "uvicorn[standard]>=0.30",
        "tomli==2.0.1; python_version < '3.11'"]


@pytest.mark.parametrize("line", [
    "-e .", "-r other.txt", "--index-url https://evil.example", "git+https://x.test/a.git",
    "pkg @ https://x.test/a.tar.gz", "./local", "/etc/passwd", "a==1 \\", "a --hash=sha256:00",
])
def test_requirements_reject_anything_that_could_build_or_redirect(
    tmp_path: Any, line: str
) -> None:
    _write(tmp_path, "requirements.txt", f"fastapi\n{line}\n")
    with pytest.raises(deps.DependencyError) as error:
        deps.python_requirements(str(tmp_path))
    assert "line 2" in str(error.value)
    assert line not in str(error.value)


def test_manifest_symlink_is_never_followed(tmp_path: Any) -> None:
    secret = tmp_path / "host_file"
    secret.write_text("fastapi\n")
    repo = tmp_path / "repo"
    repo.mkdir()
    os.symlink(secret, repo / "requirements.txt")
    with pytest.raises(deps.DependencyError):
        deps.python_requirements(str(repo))


def test_package_json_is_reduced_to_registry_dependencies(tmp_path: Any) -> None:
    _write(tmp_path, "package.json", json.dumps({
        "scripts": {"postinstall": "evil"}, "dependencies": {"left-pad": "^1.3.0"},
        "devDependencies": {"@types/node": "20.x"}, "overrides": {"a": "git://x"}}))
    manifest = deps.node_manifest(str(tmp_path))
    assert manifest is not None
    assert json.loads(manifest) == {
        "name": "web2lab-deps", "private": True,
        "dependencies": {"left-pad": "^1.3.0"}, "devDependencies": {"@types/node": "20.x"}}


@pytest.mark.parametrize("spec", [
    "git+https://x.test/a.git", "user/repo", "file:../x", "https://x.test/a.tgz", "a.tgz",
    "npm:other@1", "workspace:*",
])
def test_package_json_rejects_non_registry_specs(tmp_path: Any, spec: str) -> None:
    _write(tmp_path, "package.json", json.dumps({"dependencies": {"a": spec}}))
    with pytest.raises(deps.DependencyError):
        deps.node_manifest(str(tmp_path))


def test_no_declared_dependencies_means_no_install(tmp_path: Any) -> None:
    assert deps.python_requirements(str(tmp_path)) is None
    _write(tmp_path, "package.json", '{"scripts": {"test": "x"}}')
    assert deps.node_manifest(str(tmp_path)) is None


# ---------------------------------------------------------------- worker

@pytest.fixture
def repo(db_session: Session) -> Repository:
    user = User(github_id=9101, username="deps-dev")
    db_session.add(user)
    db_session.commit()
    r = Repository(github_repo_id=91010, name="d", full_name="deps-dev/d", owner_id=user.id,
                   clone_url="https://github.com/deps-dev/d.git")
    db_session.add(r)
    db_session.commit()
    return r


class _Container:
    id = "abc"
    status = "exited"

    def __init__(self, output: str) -> None:
        self.output = output

    def start(self) -> None: ...
    def reload(self) -> None: ...
    def kill(self) -> None: ...
    def remove(self, force: bool = False) -> None: ...

    def logs(self, **kwargs: Any) -> bytes:
        return self.output.encode()


def _run(db: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch, files: Dict[str, str],
         install_output: str, test_output: str) -> "tuple[AnalysisJob, List[Dict[str, Any]]]":
    """Run the worker with only git and the Docker daemon faked."""
    configs: List[Dict[str, Any]] = []

    class Containers:
        def create(self, **config: Any) -> _Container:
            seen = dict(config)
            source = next(h for h, v in config["volumes"].items() if v["bind"] == "/workspace")
            seen["workspace_files"] = sorted(os.listdir(source))
            configs.append(seen)
            command = " ".join(config["command"])
            if "pip install" in command:
                return _Container(install_output)
            return _Container("[]" if "ruff" in command else test_output)

    class Client:
        containers = Containers()

    def clone(**kw: Any) -> bool:
        for name, content in files.items():
            path = os.path.join(kw["target_dir"], name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                fh.write(content)
        return True

    monkeypatch.setattr(docker, "from_env", lambda: Client())
    monkeypatch.setattr(tasks, "shallow_clone_repo", clone)
    monkeypatch.setattr(
        tasks, "SessionLocal",
        lambda: Session(bind=db.connection(), join_transaction_mode="create_savepoint"))
    job = AnalysisJob(repository_id=repo.id, commit_sha="a" * 40, branch="main", status="QUEUED")
    db.add(job)
    db.commit()
    assert tasks.run_analysis({"job_id": job.id})["status"] == "completed"
    db.expire_all()
    stored = db.get(AnalysisJob, job.id)
    assert stored is not None
    return stored, configs


def test_install_has_network_but_no_repository_code_and_tests_run_offline(
    db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    job, configs = _run(
        db_session, repo, monkeypatch,
        {"requirements.txt": "fastapi\n", "app.py": "x = 1\n"},
        f"ok\n{deps.INSTALL_OK}\n", "5 passed in 1s")
    install = next(c for c in configs if "pip install" in " ".join(c["command"]))
    test = next(c for c in configs if "pytest" in " ".join(c["command"]))
    assert install["network_disabled"] is False
    assert install["workspace_files"] == ["requirements.txt"]
    assert "--only-binary=:all:" in " ".join(install["command"])
    assert (install["cap_drop"], install["user"], install["read_only"]) == (
        ["ALL"], "1000:1000", True)
    assert test["network_disabled"] is True
    assert test["environment"] == {"PYTHONPATH": "/deps"}
    assert [v["mode"] for v in test["volumes"].values()] == ["ro", "ro"]
    assert all(c["network_disabled"] for c in configs if c is not install)
    assert job.metrics["tests"] == {"passed": 5, "failed": 0, "total": 5}
    assert job.metrics["test_status"] == "ok"
    assert not any(os.path.exists(h) for c in configs for h in c["volumes"])  # cleaned up


@pytest.mark.parametrize("requirements, install_output", [
    ("fastapi\n", "ERROR: No matching distribution found for fastapi"),
    ("-e .\n", ""),
])
def test_failed_install_reports_could_not_run_and_runs_no_tests(
    db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch,
    requirements: str, install_output: str,
) -> None:
    job, configs = _run(db_session, repo, monkeypatch,
                        {"requirements.txt": requirements, "app.py": "x = 1\n"},
                        install_output, "5 passed in 1s")
    assert not any("pytest" in " ".join(c["command"]) for c in configs)
    assert job.metrics["test_status"] == "could_not_run"
    assert job.metrics["test_error"]
    assert job.score == 100.0
    assert compute_repo_risk(db_session, repo, None)["zero_tests"] is False
    assert _badge_content("tests", job)[1] == "could not run"


def test_repository_without_tests_still_raises_zero_tests(
    db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    job, _ = _run(db_session, repo, monkeypatch, {"app.py": "x = 1\n"}, "",
                  "no tests ran in 0.01s")
    assert job.metrics["test_status"] == "none"
    assert compute_repo_risk(db_session, repo, None)["zero_tests"] is True


def test_secrets_in_test_files_cost_nothing_and_raise_no_signal(
    db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    job, _ = _run(db_session, repo, monkeypatch, {"tests/test_login.py": GENERIC}, "",
                  "1 passed in 0.1s")
    assert job.score == 100.0
    assert (job.metrics["secrets_count"], job.metrics["secrets_in_tests_count"]) == (0, 1)
    assert compute_repo_risk(db_session, repo, None)["secret_detected"] is False
    findings: List[AnalysisFinding] = list(job.findings)
    assert len(findings) == 1
    body = format_pr_comment_body(job, repo, {}, findings)
    assert "in test file" in body
    assert "Security Alert" not in body


def test_findings_page_labels_test_file_secrets(
    client: Any, db_session: Session, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.auth.session import create_session

    job, _ = _run(db_session, repo, monkeypatch, {"tests/test_login.py": GENERIC}, "",
                  "ImportError while loading conftest")
    client.cookies.set("web2lab_session",
                       create_session(user_id=repo.owner_id, role="developer"))
    page = client.get(f"/dashboard/jobs/{job.id}").text
    assert 'data-label="in-test-file"' in page
    assert "Tests could not run" in page
    assert "could not run" in client.get(f"/dashboard/repos/{repo.id}").text


def test_rq_timeout_covers_every_container(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.worker import queue

    seen: Dict[str, Any] = {}

    class FakeQueue:
        def enqueue(self, *args: Any, **kwargs: Any) -> Any:
            seen.update(kwargs)
            return type("J", (), {"id": "x"})()

    monkeypatch.setattr(queue, "get_rq_queue", lambda name="analysis": FakeQueue())
    queue.enqueue_analysis_job(1, 1, "a", "main")
    limit: Optional[int] = seen.get("job_timeout")
    assert limit is not None and limit >= 7 * sandbox.get_settings().ANALYSIS_TIMEOUT_SECONDS
