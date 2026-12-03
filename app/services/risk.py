"""Professor risk signals (D-014) and class reports (C-004)."""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.analysis import AnalysisJob
from app.models.class_group import ClassGroup
from app.models.repository import Repository
from app.services.activity import as_utc, commit_times

CRAMMING_WINDOW = timedelta(hours=48)
CRAMMING_SHARE = 0.7
CRAMMING_MIN_COMMITS = 3  # a brand-new repository with 1-2 commits is never flagged
SIGNALS = ("secret_detected", "zero_tests", "cramming", "tests_could_not_run")


def compute_repo_risk(
    db: Session,
    repo: Repository,
    deadline: Optional[datetime],
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Signals for one repository (D-014).

    (a)/(b)/(d) come from the latest COMPLETED analysis; with none, they are not raised.
    (c) at least 3 commits up to the reference time (class deadline, else now), and
    more than 70% of them fall in the 48h before it.
    """
    ref = as_utc(deadline) if deadline else as_utc(now or datetime.now(timezone.utc))
    job = (
        db.query(AnalysisJob)
        .filter(AnalysisJob.repository_id == repo.id, AnalysisJob.status == "COMPLETED")
        .order_by(AnalysisJob.id.desc())
        .first()
    )
    metrics = (job.metrics or {}) if job else {}
    # Tests that could not run say nothing about whether there are any: separate signal (d)
    could_not_run = metrics.get("test_status") == "could_not_run"
    no_tests = int(metrics.get("tests", {}).get("total", 0)) == 0 and not could_not_run

    times = [t for t in commit_times(db, [repo.id]) if t <= ref]
    in_window = sum(1 for t in times if t > ref - CRAMMING_WINDOW)
    share = in_window / len(times) if times else 0.0

    risk: Dict[str, Any] = {
        "repository_id": repo.id,
        "full_name": repo.full_name,
        "latest_score": job.score if job else None,
        "latest_job_id": job.id if job else None,
        "secret_detected": bool(job) and int(metrics.get("secrets_count", 0)) > 0,
        "zero_tests": bool(job) and no_tests,
        "tests_could_not_run": bool(job) and could_not_run,
        "cramming": len(times) >= CRAMMING_MIN_COMMITS and share > CRAMMING_SHARE,
        "window_share": share,
        "commit_count": len(times),
    }
    risk["signals"] = [s for s in SIGNALS if risk[s]]
    return risk


def class_report(
    db: Session, group: ClassGroup, now: Optional[datetime] = None
) -> List[Dict[str, Any]]:
    """One row per enrolled student: repositories with signals, averages, alert count."""
    rows: List[Dict[str, Any]] = []
    for enrolment in sorted(group.students, key=lambda e: e.student.username):
        student = enrolment.student
        repos = (
            db.query(Repository)
            .filter(Repository.owner_id == student.id, Repository.is_active.is_(True))
            .order_by(Repository.full_name)
            .all()
        )
        risks = [compute_repo_risk(db, r, group.deadline, now) for r in repos]
        scores = [r["latest_score"] for r in risks if r["latest_score"] is not None]
        signals = [s for s in SIGNALS if any(s in r["signals"] for r in risks)]
        rows.append({
            "user_id": student.id,
            "username": student.username,
            "repository_count": len(repos),
            "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
            "risk_signals": signals,
            "alert_count": sum(len(r["signals"]) for r in risks),
            "repositories": risks,
        })
    return rows
