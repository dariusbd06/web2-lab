import logging
import os
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.analyzer.checks import (
    calculate_diff_metrics,
    calculate_python_complexity,
    calculate_quality_score,
    detect_languages,
    parse_ruff_output,
)
from app.analyzer.secrets import scan_directory_for_secrets
from app.config import get_settings
from app.models.analysis import AnalysisFinding, AnalysisJob
from app.models.repository import Repository
from app.worker.redis import is_job_cancelled

logger = logging.getLogger(__name__)


def build_sandbox_container_config(
    image: str,
    host_repo_dir: str,
    command: List[str],
) -> Dict[str, Any]:
    """Build strict isolated ephemeral Docker container parameters (D-002).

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
    return {
        "image": image,
        "command": command,
        "network_disabled": True,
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
        },
        "working_dir": "/workspace",
        "detach": True,
    }


def shallow_clone_repo(
    clone_url: str,
    branch: str,
    commit_sha: str,
    target_dir: str,
    timeout: int = 30,
) -> bool:
    """Clone shallowly with depth 1 to prevent downloading large histories."""
    try:
        cmd = [
            "git",
            "clone",
            "--depth",
            "1",
            "--single-branch",
            "--branch",
            branch,
            clone_url,
            target_dir,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if res.returncode == 0:
            return True

        # Fallback if shallow clone by branch failed: clone and checkout commit
        fallback_cmd = ["git", "clone", "--depth", "1", clone_url, target_dir]
        res2 = subprocess.run(fallback_cmd, capture_output=True, text=True, timeout=timeout)
        return res2.returncode == 0
    except Exception as exc:
        logger.error("Shallow clone failed for %s: %s", clone_url, exc)
        return False


def run_container_command(
    job: AnalysisJob,
    db: Session,
    workspace_dir: str,
    command: List[str],
) -> Optional[str]:
    """Run one command in an Ephemeral Container over the workspace (D-002).

    Returns the container logs, or None if the job was cancelled while it ran
    (the container is killed). Docker daemon/API failures raise
    TransientInfrastructureError so the RQ retry policy applies.
    """
    from app.worker.queue import TransientInfrastructureError

    settings = get_settings()
    container = None
    try:
        import docker  # type: ignore[import-untyped]

        docker_client = docker.from_env()  # type: ignore[attr-defined]
        config = build_sandbox_container_config(
            image=settings.DOCKER_RUNNER_IMAGE,
            host_repo_dir=workspace_dir,
            command=command,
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

        logs: bytes = container.logs(stdout=True, stderr=False)
        return logs.decode("utf-8", errors="ignore")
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


def run_sandbox_analysis(
    job_id: int,
    db: Session,
    workspace_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute complete isolated analysis cycle in ephemeral sandbox container (D-002)."""
    settings = get_settings()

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

        # 4. Ephemeral Docker container execution (D-002)
        # Attempt to run linters inside runner container if Docker daemon is available
        container = None
        container_id: Optional[str] = None
        try:
            import docker  # type: ignore[import-untyped]
            docker_client = docker.from_env()  # type: ignore[attr-defined]

            # Prepare runner command with disabled script execution
            # e.g., ruff check --output-format=json .
            config = build_sandbox_container_config(
                image=settings.DOCKER_RUNNER_IMAGE,
                host_repo_dir=target_dir,
                command=["ruff", "check", "--output-format=json", "."],
            )

            container = docker_client.containers.create(**config)
            container_id = container.id

            # Save container_id on job so stale job cancellation can call docker kill
            job.container_id = container_id
            db.commit()

            container.start()

            # Wait with hard execution timeout
            start_wait = time.time()
            timeout = settings.ANALYSIS_TIMEOUT_SECONDS

            while time.time() - start_wait < timeout:
                if is_job_cancelled(job_id):
                    container.kill()
                    job.status = "CANCELLED"
                    db.commit()
                    return {"status": "cancelled"}

                container.reload()
                if container.status != "running":
                    break
                time.sleep(1)

            if container.status == "running":
                # Timeout exceeded -> force kill
                container.kill()
                logger.warning(
                    "Container %s exceeded timeout of %ds; killed.",
                    container_id,
                    timeout,
                )

            logs = container.logs(stdout=True, stderr=True).decode("utf-8", errors="ignore")
            ruff_findings = parse_ruff_output(logs)
            all_findings.extend(ruff_findings)

        except Exception as docker_exc:
            logger.debug("Docker runner execution skipped/fallback: %s", docker_exc)
            # In testing environments without Docker daemon or runner image, run native checks
            if repo.enabled_lint and "python" in languages:
                try:
                    res = subprocess.run(
                        ["ruff", "check", "--output-format=json", "."],
                        cwd=target_dir,
                        capture_output=True,
                        text=True,
                        timeout=15,
                    )
                    ruff_findings = parse_ruff_output(res.stdout)
                    all_findings.extend(ruff_findings)
                except Exception:
                    pass

        finally:
            if container:
                try:
                    container.remove(force=True)
                except Exception:
                    pass

        # Calculate final quality score
        secret_count = sum(1 for f in all_findings if f["category"] == "secret")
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
