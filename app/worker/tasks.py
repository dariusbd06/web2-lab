import logging
import os
import shutil
import tempfile
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.analyzer.checks import (
    RUFF_COMMAND,
    calculate_diff_metrics,
    calculate_python_complexity,
    calculate_quality_score,
    classify_test_run,
    detect_languages,
    lint_run,
    parse_test_output,
)
from app.analyzer.deps import INSTALL_OK, DependencyError, manifest_for
from app.analyzer.sandbox import (
    is_allowed_clone_url,
    run_container_command,
    run_dependency_install,
    shallow_clone_repo,
)
from app.analyzer.secrets import is_counted_secret, scan_directory_for_secrets
from app.db.session import SessionLocal
from app.models.analysis import AnalysisFinding, AnalysisJob
from app.models.repository import Repository
from app.models.user import User
from app.services.analytics import compute_commit_comparison, get_previous_completed_job
from app.services.badges import invalidate_repo_badges
from app.services.pr_commenter import post_or_update_pr_comment
from app.worker.queue import TransientInfrastructureError, transient_retries_remaining
from app.worker.redis import (
    get_redis_client,
    is_job_cancelled,
    record_worker_heartbeat,
)

logger = logging.getLogger(__name__)

# D-013: test runners execute only inside the Ephemeral Container (--network=none).
# The workspace is read-only, so caches and npm's HOME go to the container's /tmp.
TEST_COMMANDS: Dict[str, List[str]] = {
    "python": ["sh", "-c", "python -m pytest -q -p no:cacheprovider 2>&1"],
    "javascript": ["sh", "-c", "HOME=/tmp npm test --ignore-scripts 2>&1"],
    "php": [
        "sh", "-c",
        "if [ -x vendor/bin/phpunit ]; then vendor/bin/phpunit 2>&1; else phpunit 2>&1; fi",
    ],
}


def _mark_cancelled(db: Session, job: AnalysisJob) -> Dict[str, Any]:
    logger.info("Job %d cancelled", job.id)
    job.status = "CANCELLED"
    job.completed_at = datetime.now(timezone.utc)
    db.commit()
    return {"status": "cancelled", "job_id": job.id}


def _last_line(output: str) -> str:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[-1][:200] if lines else "no output (timed out?)"


def _run_tests(
    job: AnalysisJob, db: Session, repo_dir: str, language: str, deps_dir: str
) -> Optional[Tuple[Dict[str, int], str, str]]:
    """Install dependencies, then run one language's tests offline (D-012, D-013).

    Returns (counts, status, reason), or None if the job was cancelled.
    """
    nothing = {"passed": 0, "failed": 0, "total": 0}
    try:
        manifest = manifest_for(repo_dir, language)
    except DependencyError as exc:
        return nothing, "could_not_run", str(exc)

    options: Dict[str, Any] = {}
    if manifest:
        installed = run_dependency_install(job, db, language, manifest, deps_dir)
        if installed is None:
            return None
        if INSTALL_OK not in installed.splitlines():
            reason = f"Dependency installation failed: {_last_line(installed)}"
            return nothing, "could_not_run", reason
        if language == "python":
            site = os.path.join(deps_dir, "site")
            options = {"extra_volumes": {site: {"bind": "/deps", "mode": "ro"}},
                       "environment": {"PYTHONPATH": "/deps"}}
        else:
            # The workspace is read-only, so the mount point must exist; never follow a link
            target = os.path.join(repo_dir, "node_modules")
            if os.path.islink(target) or os.path.isfile(target):
                os.remove(target)
            os.makedirs(target, exist_ok=True)
            modules = os.path.join(deps_dir, "app", "node_modules")
            options = {"extra_volumes": {modules: {"bind": "/workspace/node_modules",
                                                   "mode": "ro"}}}

    output = run_container_command(job, db, repo_dir, TEST_COMMANDS[language], **options)
    if output is None:
        return None
    counts = parse_test_output(output)
    state = classify_test_run(output, counts)
    if state == "could_not_run":
        return nothing, state, f"The test run did not finish: {_last_line(output)}"
    return counts, state, ""


def run_analysis(payload: Dict[str, Any]) -> Dict[str, Any]:
    """RQ task handler: complete end-to-end Analiză lifecycle for one Job de Analiză.

    Error classification:
    - TransientInfrastructureError (Docker daemon unreachable, etc.) is re-raised
      so the RQ retry policy runs; the job goes back to QUEUED, or to FAILED when
      no retry is left.
    - Any other error (repository/code problem) marks the job FAILED, no retry.
    """
    job_id = payload.get("job_id")
    if not job_id:
        raise ValueError("Missing job_id in analysis task payload")

    db: Session = SessionLocal()
    worker_id = f"worker_{os.getpid()}"
    temp_dir: Optional[str] = None

    try:
        job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
        if not job:
            logger.error("Job %d not found in database", job_id)
            return {"status": "error", "message": "Job not found"}

        # Early cancellation (D-003)
        if is_job_cancelled(job_id) or job.status == "CANCELLED":
            return _mark_cancelled(db, job)

        repo = db.query(Repository).filter(Repository.id == job.repository_id).first()
        if not repo:
            job.status = "FAILED"
            job.error_message = "Repository record not found"
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            return {"status": "failed", "error": job.error_message}

        owner = db.query(User).filter(User.id == repo.owner_id).first()

        job.status = "RUNNING"
        job.started_at = datetime.now(timezone.utc)
        job.error_message = None
        db.commit()
        record_worker_heartbeat(worker_id, job_id, ttl=60)

        # 1. Shallow clone (download only; nothing from the repo runs on the host, D-002)
        temp_dir = tempfile.mkdtemp(prefix=f"web2lab_run_{job_id}_")
        allowed = is_allowed_clone_url(repo.clone_url)
        cloned = allowed and shallow_clone_repo(
            clone_url=repo.clone_url,
            branch=job.branch,
            commit_sha=job.commit_sha,
            target_dir=temp_dir,
            timeout=30,
            **({"pr_number": job.pr_number} if job.pr_number else {}),
        )
        if not cloned:
            job.status = "FAILED"
            job.error_message = (
                f"Failed to clone branch '{job.branch}' at commit '{job.commit_sha[:7]}'"
                if allowed else "Only https://github.com/ repositories can be analysed"
            )
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            return {"status": "failed", "error": job.error_message}

        if is_job_cancelled(job_id):
            return _mark_cancelled(db, job)
        record_worker_heartbeat(worker_id, job_id, ttl=60)

        languages = sorted(detect_languages(temp_dir))
        all_findings: List[Dict[str, Any]] = []

        # 2. Secret scanning (D-004: findings carry only the partial hash)
        if repo.enabled_secrets:
            all_findings.extend(scan_directory_for_secrets(temp_dir))

        # 3. Cyclomatic complexity
        avg_complexity = 1.0
        max_complexity = 1
        if repo.enabled_complexity and "python" in languages:
            avg_complexity, max_complexity, cc_findings = calculate_python_complexity(temp_dir)
            all_findings.extend(cc_findings)

        # 4. Diff metrics
        diff_metrics = calculate_diff_metrics(temp_dir)

        # 5. Lint inside the Ephemeral Container (D-002)
        test_metrics = {"passed": 0, "failed": 0, "total": 0}
        audit_metrics = {"critical": 0, "high": 0, "medium": 0, "low": 0}
        lint_status = "disabled" if not repo.enabled_lint else "not_applicable"
        if repo.enabled_lint and "python" in languages:
            logs = run_container_command(job, db, temp_dir, RUFF_COMMAND)
            if logs is None:
                return _mark_cancelled(db, job)
            lint_status, lint_findings = lint_run(logs)
            all_findings.extend(lint_findings)

        # 6. Dependencies, then tests inside the Ephemeral Container (D-012, D-013)
        test_states: List[str] = []
        test_errors: List[str] = []
        if repo.enabled_tests:
            for language in languages:
                if language == "javascript" and not os.path.exists(
                    os.path.join(temp_dir, "package.json")
                ):
                    continue
                if language not in TEST_COMMANDS:
                    continue
                deps_dir = tempfile.mkdtemp(prefix=f"web2lab_deps_{job_id}_")
                try:
                    result = _run_tests(job, db, temp_dir, language, deps_dir)
                finally:
                    shutil.rmtree(deps_dir, ignore_errors=True)
                if result is None:
                    return _mark_cancelled(db, job)
                counts, state, reason = result
                for key in test_metrics:
                    test_metrics[key] += counts[key]
                test_states.append(state)
                if reason:
                    test_errors.append(f"{language}: {reason}")
                record_worker_heartbeat(worker_id, job_id, ttl=60)
        if not repo.enabled_tests:
            test_status = "disabled"
        elif "could_not_run" in test_states:
            test_status = "could_not_run"
        else:
            test_status = "ok" if test_metrics["total"] else "none"

        if is_job_cancelled(job_id):
            return _mark_cancelled(db, job)

        # 7. Quality score, metrics and commit-to-commit comparison
        secret_count = sum(
            1 for f in all_findings if is_counted_secret(f["category"], f.get("details"))
        )
        secrets_in_tests = sum(1 for f in all_findings if f["category"] == "secret") - secret_count
        lint_count = sum(1 for f in all_findings if f["category"] == "lint")
        score = calculate_quality_score(
            test_metrics=test_metrics,
            lint_findings_count=lint_count,
            avg_complexity=avg_complexity,
            audit_critical_count=audit_metrics.get("critical", 0),
            secret_findings_count=secret_count,
        )

        finding_objects = [
            AnalysisFinding(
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
            for f in all_findings
        ]

        job.score = score
        metrics: Dict[str, Any] = {
            "lint_count": lint_count,
            "lint_status": lint_status,
            # No dependency audit runs yet (Q-010): never present its zeros as a result
            "audit_status": "not_run",
            "secrets_count": secret_count,
            "secrets_in_tests_count": secrets_in_tests,
            "tests": test_metrics,
            "test_status": test_status,
            "test_error": "; ".join(test_errors),
            "complexity": {"avg": avg_complexity, "max": max_complexity},
            "audit": audit_metrics,
            "languages": languages,
            "diff": diff_metrics,
        }
        job.metrics = metrics

        prev_job = get_previous_completed_job(
            db=db,
            repository_id=repo.id,
            branch=job.branch,
            current_job_id=job.id,
        )
        comparison = compute_commit_comparison(
            current_job=job,
            previous_job=prev_job,
            current_findings=finding_objects,
            previous_findings=list(prev_job.findings) if prev_job else [],
        )
        # Assign a new dict: in-place mutation of a JSON column is not tracked
        job.metrics = {**metrics, "comparison": comparison}

        # Last cancellation check before the job becomes COMPLETED
        if is_job_cancelled(job_id):
            db.rollback()  # do not persist score/metrics of a cancelled job
            return _mark_cancelled(db, job)

        db.add_all(finding_objects)
        job.status = "COMPLETED"
        job.completed_at = datetime.now(timezone.utc)
        job.summary = (
            f"Review completed (Score: {score}/100). "
            f"Findings: {len(all_findings)} (Secrets: {secret_count}, "
            f"in test files: {secrets_in_tests}, Lint: {lint_count})."
            + (" Tests could not run." if test_status == "could_not_run" else "")
            + (" Lint could not run." if lint_status == "could_not_run" else "")
        )
        db.commit()
        invalidate_repo_badges(repo.full_name)  # C-006

        # 8. Automated GitHub PR comment (C-005)
        if job.pr_number and not is_job_cancelled(job_id):
            post_or_update_pr_comment(
                job=job,
                repo=repo,
                comparison=comparison,
                findings=finding_objects,
                access_token=owner.github_access_token if owner else None,
            )

        return {
            "status": "completed",
            "job_id": job.id,
            "score": score,
            "findings_count": len(all_findings),
        }

    except TransientInfrastructureError as exc:
        db.rollback()
        job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
        if job and job.status != "CANCELLED":
            job.error_message = str(exc)
            if transient_retries_remaining():
                logger.warning("Transient error on job %d, RQ will retry: %s", job_id, exc)
                job.status = "QUEUED"
            else:
                logger.error("Transient error on job %d, retries exhausted: %s", job_id, exc)
                job.status = "FAILED"
                job.completed_at = datetime.now(timezone.utc)
            db.commit()
        raise

    except Exception as exc:
        logger.error("Non-transient error on job %d: %s", job_id, exc)
        db.rollback()
        job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
        if job and job.status != "CANCELLED":
            job.status = "FAILED"
            job.error_message = str(exc)
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
        return {"status": "failed", "error": str(exc)}

    finally:
        if temp_dir and os.path.exists(temp_dir):
            shutil.rmtree(temp_dir, ignore_errors=True)
        get_redis_client().delete(f"worker:heartbeat:{worker_id}")
        db.close()
