from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.analyzer.secrets import is_counted_secret
from app.models.analysis import AnalysisFinding, AnalysisJob


def get_previous_completed_job(
    db: Session,
    repository_id: int,
    branch: str,
    current_job_id: int,
) -> Optional[AnalysisJob]:
    """Retrieve the most recent completed job on the same repository and branch."""
    return (
        db.query(AnalysisJob)
        .filter(
            AnalysisJob.repository_id == repository_id,
            AnalysisJob.branch == branch,
            AnalysisJob.status == "COMPLETED",
            AnalysisJob.id < current_job_id,
        )
        .order_by(AnalysisJob.id.desc())
        .first()
    )


def compute_commit_comparison(
    current_job: AnalysisJob,
    previous_job: Optional[AnalysisJob],
    current_findings: Optional[List[AnalysisFinding]] = None,
    previous_findings: Optional[List[AnalysisFinding]] = None,
) -> Dict[str, Any]:
    """Calculate commit-to-commit deltas against the previous completed job."""
    comparison: Dict[str, Any] = {
        "has_previous": previous_job is not None,
        "score_delta": 0.0,
        "tests_passed_delta": 0,
        "tests_failed_delta": 0,
        "avg_complexity_delta": 0.0,
        "lint_issues_delta": 0,
        "new_findings_count": 0,
        "resolved_findings_count": 0,
    }

    if not previous_job:
        return comparison

    curr_score = current_job.score or 0.0
    prev_score = previous_job.score or 0.0
    comparison["score_delta"] = round(curr_score - prev_score, 1)

    curr_metrics = current_job.metrics or {}
    prev_metrics = previous_job.metrics or {}

    curr_tests = curr_metrics.get("tests", {})
    prev_tests = prev_metrics.get("tests", {})
    comparison["tests_passed_delta"] = curr_tests.get("passed", 0) - prev_tests.get("passed", 0)
    comparison["tests_failed_delta"] = curr_tests.get("failed", 0) - prev_tests.get("failed", 0)

    curr_cc = curr_metrics.get("complexity", {}).get("avg", 1.0)
    prev_cc = prev_metrics.get("complexity", {}).get("avg", 1.0)
    comparison["avg_complexity_delta"] = round(curr_cc - prev_cc, 2)

    curr_lint = curr_metrics.get("lint_count", 0)
    prev_lint = prev_metrics.get("lint_count", 0)
    comparison["lint_issues_delta"] = curr_lint - prev_lint

    # Finding differential comparison (by file_path + rule_id)
    if current_findings is not None and previous_findings is not None:
        prev_keys = {
            (f.file_path, f.rule_id, f.line_number) for f in previous_findings
        }
        curr_keys = {
            (f.file_path, f.rule_id, f.line_number) for f in current_findings
        }
        comparison["new_findings_count"] = len(curr_keys - prev_keys)
        comparison["resolved_findings_count"] = len(prev_keys - curr_keys)

    return comparison


def get_repo_trend_timeline(
    db: Session,
    repository_id: int,
    branch: Optional[str] = None,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """Retrieve chronological completed jobs for trend visualization."""
    query = db.query(AnalysisJob).filter(
        AnalysisJob.repository_id == repository_id,
        AnalysisJob.status == "COMPLETED",
    )
    if branch:
        query = query.filter(AnalysisJob.branch == branch)

    # The latest `limit` jobs, returned oldest first
    jobs = list(reversed(query.order_by(AnalysisJob.id.desc()).limit(limit).all()))

    timeline: List[Dict[str, Any]] = []
    for j in jobs:
        metrics = j.metrics or {}
        findings_count = len(j.findings) if j.findings else 0
        secrets_count = sum(1 for f in j.findings if is_counted_secret(f.category, f.details))
        timeline.append({
            "job_id": j.id,
            "commit_sha": j.commit_sha[:7],
            "full_sha": j.commit_sha,
            "branch": j.branch,
            "score": j.score,
            "completed_at": j.completed_at.isoformat() if j.completed_at else None,
            "findings_count": findings_count,
            "secrets_count": secrets_count,
            "tests_passed": metrics.get("tests", {}).get("passed", 0),
            "tests_failed": metrics.get("tests", {}).get("failed", 0),
            "tests_total": metrics.get("tests", {}).get("total", 0),
            "avg_complexity": metrics.get("complexity", {}).get("avg", 1.0),
        })

    return timeline
