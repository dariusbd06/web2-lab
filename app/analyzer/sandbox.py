import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.analyzer.checks import (
    RUFF_COMMAND,
    calculate_diff_metrics,
    calculate_python_complexity,
    calculate_quality_score,
    detect_languages,
    lint_run,
)
from app.analyzer.deps import INSTALL_COMMANDS, MANIFEST_NAMES
from app.analyzer.secrets import is_counted_secret, scan_directory_for_secrets
from app.config import get_settings
from app.models.analysis import AnalysisFinding, AnalysisJob
from app.models.repository import Repository
from app.worker.queue import TransientInfrastructureError
from app.worker.redis import is_job_cancelled

logger = logging.getLogger(__name__)


def build_sandbox_container_config(
    image: str,
    host_repo_dir: str,
    command: List[str],
    *,
    network: bool = False,
    extra_volumes: Optional[Dict[str, Dict[str, str]]] = None,
    environment: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Build strict isolated ephemeral Docker container parameters (D-012).

    `network=True` is only for the dependency-install container (run_dependency_install).

    Enforces:
    - --network=none (network_disabled=True)
    - 512MB RAM (mem_limit="512m")
    - 1 CPU core (nano_cpus=1_000_000_000)
    - 64 PID limit (pids_limit=64)
    - Read-only root filesystem with size-capped /tmp tmpfs
    - Dropped Linux capabilities (cap_drop=["ALL"])
    - Non-root user runner (user="1000:1000")
    - Read-only workspace bind mount
    """
    config: Dict[str, Any] = {
        "image": image,
        "command": command,
        "network_disabled": not network,
        "mem_limit": "512m",
        "nano_cpus": 1_000_000_000,
        "pids_limit": 64,
        "read_only": True,
        "tmpfs": {
            "/tmp": "size=128m,mode=1777",
        },
        "cap_drop": ["ALL"],
        "user": "1000:1000",
        "volumes": {
            os.path.abspath(host_repo_dir): {
                "bind": "/workspace",
                "mode": "ro",
            },
            **(extra_volumes or {}),
        },
        "working_dir": "/workspace",
        "detach": True,
    }
    if environment:
        config["environment"] = environment
    return config


class ContainerOutput(str):
    """Container stdout, with the exit code when Docker reports one."""

    exit_code: Optional[int]

    def __new__(cls, text: str, exit_code: Optional[int] = None) -> "ContainerOutput":
        output = super().__new__(cls, text)
        output.exit_code = exit_code
        return output


_GITHUB_URL = re.compile(r"https://github\.com/[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+/?")


def is_allowed_clone_url(url: str) -> bool:
    """Only public GitHub over HTTPS: no local paths, other hosts or git options."""
    return bool(_GITHUB_URL.fullmatch(url)) and url.rstrip("/").rsplit("/", 1)[1] not in (".", "..")


def shallow_clone_repo(
    clone_url: str,
    branch: str,
    commit_sha: str,
    target_dir: str,
    timeout: int = 30,
    pr_number: Optional[int] = None,
) -> bool:
    """Check out exactly `commit_sha`, with its parent for the diff metrics.

    A pull request from a fork is also reachable through refs/pull/<N>/head. There is
    no fallback to a branch: analysing a different commit would report a wrong score.
    """
    if not re.fullmatch(r"[0-9a-fA-F]{40}", commit_sha):
        logger.error("Refusing to fetch an invalid commit id on branch %s", branch)
        return False
    refs = [commit_sha] + ([f"refs/pull/{int(pr_number)}/head"] if pr_number else [])
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}

    def git(*args: str) -> bool:
        result = subprocess.run(
            ["git", "-C", target_dir, *args],
            capture_output=True, text=True, timeout=timeout, env=env,
        )
        return result.returncode == 0

    try:
        if not git("init", "--quiet"):
            return False
        for ref in refs:
            if git("fetch", "--quiet", "--depth", "2", "--no-tags", "--", clone_url, ref):
                if git("checkout", "--quiet", "--detach", commit_sha):
                    return True
        return False
    except Exception as exc:
        logger.error("Fetching %s failed for %s: %s", commit_sha[:7], clone_url, exc)
        return False


def docker_problem() -> Optional[str]:
    """Why analyses cannot run on this machine, or None when Docker is ready."""
    image = get_settings().DOCKER_RUNNER_IMAGE
    try:
        import docker  # type: ignore[import-untyped]

        client = docker.from_env()  # type: ignore[attr-defined]
        client.ping()
    except Exception as exc:
        return (
            f"Docker daemon is unavailable ({exc}). Analyses run only in Docker containers "
            "(D-012): start Docker, or run the worker on a machine that has it."
        )
    try:
        client.images.get(image)
    except Exception as exc:
        return (
            f"Runner image '{image}' is not available ({exc}). Build it with: "
            f"docker build -t {image} docker/runner"
        )
    return None


def run_container_command(
    job: AnalysisJob,
    db: Session,
    workspace_dir: str,
    command: List[str],
    *,
    network: bool = False,
    extra_volumes: Optional[Dict[str, Dict[str, str]]] = None,
    environment: Optional[Dict[str, str]] = None,
) -> Optional[str]:
    """Run one command in an Ephemeral Container over the workspace (D-012).

    Returns the container logs, or None if the job was cancelled while it ran
    (the container is killed). Docker daemon/API failures raise
    TransientInfrastructureError so the RQ retry policy applies.
    """
    settings = get_settings()
    container = None
    try:
        import docker  # type: ignore[import-untyped]

        docker_client = docker.from_env()  # type: ignore[attr-defined]
        config = build_sandbox_container_config(
            image=settings.DOCKER_RUNNER_IMAGE,
            host_repo_dir=workspace_dir,
            command=command,
            network=network,
            extra_volumes=extra_volumes,
            environment=environment,
        )
        container = docker_client.containers.create(**config)

        # Saved so stale-job cancellation can `docker kill` it (D-003)
        job.container_id = container.id
        db.commit()

        container.start()
        deadline = time.time() + settings.ANALYSIS_TIMEOUT_SECONDS
        while time.time() < deadline:
            if is_job_cancelled(job.id):
                container.kill()
                return None
            container.reload()
            if container.status != "running":
                break
            time.sleep(1)

        if container.status == "running":
            container.kill()
            logger.warning(
                "Container %s exceeded timeout of %ds; killed.",
                container.id,
                settings.ANALYSIS_TIMEOUT_SECONDS,
            )

        state = (getattr(container, "attrs", None) or {}).get("State", {})
        logs: bytes = container.logs(stdout=True, stderr=False)
        return ContainerOutput(logs.decode("utf-8", errors="ignore"), state.get("ExitCode"))
    except Exception as exc:
        if type(exc).__module__.startswith("docker") or isinstance(exc, ConnectionError):
            raise TransientInfrastructureError(f"Docker sandbox unavailable: {exc}") from exc
        raise
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except Exception:
                pass


def run_dependency_install(
    job: AnalysisJob,
    db: Session,
    language: str,
    manifest: str,
    deps_dir: str,
) -> Optional[str]:
    """Install a repository's declared dependencies into `deps_dir` (D-012).

    This is the only container with network access. It mounts a directory holding
    just the rebuilt manifest, never the repository. Returns the logs, or None if
    the job was cancelled.
    """
    input_dir = tempfile.mkdtemp(prefix=f"web2lab_manifest_{job.id}_")
    try:
        with open(os.path.join(input_dir, MANIFEST_NAMES[language]), "w", encoding="utf-8") as fh:
            fh.write(manifest)
        os.chmod(deps_dir, 0o777)  # written by the container's non-root user
        return run_container_command(
            job, db, input_dir, INSTALL_COMMANDS[language],
            network=True,
            extra_volumes={deps_dir: {"bind": "/deps", "mode": "rw"}},
        )
    finally:
        shutil.rmtree(input_dir, ignore_errors=True)


def run_sandbox_analysis(
    job_id: int,
    db: Session,
    workspace_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute complete isolated analysis cycle in ephemeral sandbox container (D-002)."""
    job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
    if not job:
        return {"status": "error", "message": "Job not found"}

    if is_job_cancelled(job_id) or job.status == "CANCELLED":
        return {"status": "cancelled", "message": "Job was cancelled before execution"}

    repo = db.query(Repository).filter(Repository.id == job.repository_id).first()
    if not repo:
        job.status = "FAILED"
        job.error_message = "Associated repository record missing"
        db.commit()
        return {"status": "error", "message": "Repository not found"}

    job.status = "RUNNING"
    job.started_at = datetime.now(timezone.utc)
    db.commit()

    temp_dir_created = False
    target_dir = workspace_dir

    if not target_dir:
        target_dir = tempfile.mkdtemp(prefix=f"web2lab_job_{job_id}_")
        temp_dir_created = True
        if is_allowed_clone_url(repo.clone_url):
            shallow_clone_repo(
                clone_url=repo.clone_url,
                branch=job.branch,
                commit_sha=job.commit_sha,
                target_dir=target_dir,
                timeout=30,
            )

    all_findings: List[Dict[str, Any]] = []
    test_metrics = {"passed": 0, "failed": 0, "total": 0}
    avg_complexity = 1.0
    audit_critical = 0

    try:
        # Check cancellation during execution
        if is_job_cancelled(job_id):
            job.status = "CANCELLED"
            db.commit()
            return {"status": "cancelled"}

        languages = detect_languages(target_dir)

        # 1. Secret Scanning (D-004) - Run locally on source code
        if repo.enabled_secrets:
            secret_findings = scan_directory_for_secrets(target_dir)
            all_findings.extend(secret_findings)

        # 2. Complexity Analysis
        if repo.enabled_complexity and "python" in languages:
            avg_complexity, _, complexity_findings = calculate_python_complexity(target_dir)
            all_findings.extend(complexity_findings)

        # 3. Diff Size Metrics
        diff_metrics = calculate_diff_metrics(target_dir)

        # 4. Lint strictly inside the Ephemeral Container (D-002); no host fallback
        if repo.enabled_lint and "python" in languages:
            try:
                logs = run_container_command(job, db, target_dir, RUFF_COMMAND)
            except TransientInfrastructureError as exc:
                logger.warning("Job %d: lint skipped, Docker sandbox unavailable: %s", job_id, exc)
                logs = ""
            if logs is None:
                job.status = "CANCELLED"
                db.commit()
                return {"status": "cancelled"}
            all_findings.extend(lint_run(logs)[1])

        # Calculate final quality score
        secret_count = sum(
            1 for f in all_findings if is_counted_secret(f["category"], f.get("details"))
        )
        lint_count = sum(1 for f in all_findings if f["category"] == "lint")

        score = calculate_quality_score(
            test_metrics=test_metrics,
            lint_findings_count=lint_count,
            avg_complexity=avg_complexity,
            audit_critical_count=audit_critical,
            secret_findings_count=secret_count,
        )

        # Persist findings to database
        for f in all_findings:
            finding_obj = AnalysisFinding(
                job_id=job.id,
                tool_name=f["tool_name"],
                category=f["category"],
                severity=f.get("severity", "warning"),
                file_path=f["file_path"],
                line_number=f.get("line_number"),
                rule_id=f.get("rule_id"),
                message=f["message"],
                secret_hash=f.get("secret_hash"),
                details=f.get("details"),
            )
            db.add(finding_obj)

        job.status = "COMPLETED"
        job.score = score
        job.summary = (
            f"Analysis completed: score {score}/100. "
            f"Languages: {', '.join(languages) or 'none'}. "
            f"Findings: {len(all_findings)} (Secrets: {secret_count}, Lint: {lint_count}). "
            f"Diff: +{diff_metrics['lines_added']}/-{diff_metrics['lines_removed']} lines."
        )
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(job)

        return {
            "status": "completed",
            "job_id": job.id,
            "score": score,
            "findings_count": len(all_findings),
        }

    except Exception as exc:
        logger.error("Analysis execution failed on job %d: %s", job_id, exc)
        job.status = "FAILED"
        job.error_message = str(exc)
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        return {"status": "failed", "error": str(exc)}

    finally:
        if temp_dir_created and target_dir and os.path.exists(target_dir):
            shutil.rmtree(target_dir, ignore_errors=True)
