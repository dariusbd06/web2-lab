"""Developer dashboard: repositories, check toggles, history, trends."""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.analysis import AnalysisJob
from app.models.repository import Repository
from app.models.user import User
from app.services.analysis_queue import queue_analysis
from app.services.analytics import get_repo_trend_timeline
from app.web.deps import page_user, templates

router = APIRouter()

TOGGLES = {
    "enabled_lint": "Lint",
    "enabled_tests": "Tests",
    "enabled_complexity": "Complexity",
    "enabled_audit": "Audit",
    "enabled_secrets": "Secrets",
    "enabled_pr_comments": "PR comments",
    "is_public_portfolio": "On portfolio",
}


def owned_repo(db: Session, repo_id: int, user: User) -> Repository:
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    if repo.owner_id != user.id and user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission denied")
    return repo


def latest_job(db: Session, repo_id: int, completed: bool = False) -> AnalysisJob | None:
    query = db.query(AnalysisJob).filter(AnalysisJob.repository_id == repo_id)
    if completed:
        query = query.filter(AnalysisJob.status == "COMPLETED")
    return query.order_by(AnalysisJob.id.desc()).first()


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard(
    request: Request, user: User = Depends(page_user), db: Session = Depends(get_db)
) -> Response:
    repos = (
        db.query(Repository)
        .filter(Repository.owner_id == user.id, Repository.is_active.is_(True))
        .order_by(Repository.full_name)
        .all()
    )
    rows = [
        {"repo": r, "job": latest_job(db, r.id), "scored": latest_job(db, r.id, completed=True)}
        for r in repos
    ]
    return templates.TemplateResponse(
        request, "dashboard.html", {"user": user, "rows": rows, "toggles": TOGGLES}
    )


@router.post("/dashboard/repos/{repo_id}/toggle/{field}", response_class=HTMLResponse)
def toggle_check(
    request: Request,
    repo_id: int,
    field: str,
    user: User = Depends(page_user),
    db: Session = Depends(get_db),
) -> Response:
    if field not in TOGGLES:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown setting")
    repo = owned_repo(db, repo_id, user)
    setattr(repo, field, not getattr(repo, field))
    db.commit()
    return templates.TemplateResponse(
        request, "partials/toggle.html",
        {"repo": repo, "field": field, "label": TOGGLES[field]},
    )


@router.post("/dashboard/portfolio-visibility", response_class=HTMLResponse)
def toggle_portfolio_visibility(
    request: Request, user: User = Depends(page_user), db: Session = Depends(get_db)
) -> Response:
    user.portfolio_public = not user.portfolio_public
    db.commit()
    return templates.TemplateResponse(request, "partials/visibility.html", {"user": user})


@router.get("/dashboard/repos/{repo_id}", response_class=HTMLResponse)
def repo_detail(
    request: Request, repo_id: int, user: User = Depends(page_user), db: Session = Depends(get_db)
) -> Response:
    repo = owned_repo(db, repo_id, user)
    jobs = (
        db.query(AnalysisJob)
        .filter(AnalysisJob.repository_id == repo.id)
        .order_by(AnalysisJob.id.desc())
        .limit(50)
        .all()
    )
    timeline = get_repo_trend_timeline(db, repo.id, limit=50)
    return templates.TemplateResponse(
        request, "repo_detail.html",
        {"user": user, "repo": repo, "jobs": jobs, "timeline": timeline},
    )


@router.post("/dashboard/repos/{repo_id}/analyze")
def trigger_analysis(
    repo_id: int, user: User = Depends(page_user), db: Session = Depends(get_db)
) -> Response:
    """Re-run the analysis of the latest analysed commit on the default branch."""
    repo = owned_repo(db, repo_id, user)
    last = (
        db.query(AnalysisJob)
        .filter(
            AnalysisJob.repository_id == repo.id,
            AnalysisJob.branch == repo.default_branch,
            AnalysisJob.status == "COMPLETED",
        )
        .order_by(AnalysisJob.id.desc())
        .first()
    )
    if last is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No analysed commit yet; push to the repository first",
        )
    queue_analysis(db, repo, commit_sha=last.commit_sha, branch=last.branch,
                   triggered_by="manual")
    return RedirectResponse(f"/dashboard/repos/{repo.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/dashboard/jobs/{job_id}", response_class=HTMLResponse)
def job_detail(
    request: Request, job_id: int, user: User = Depends(page_user), db: Session = Depends(get_db)
) -> Response:
    job = db.get(AnalysisJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    repo = owned_repo(db, job.repository_id, user)
    findings = sorted(job.findings, key=lambda f: (f.category, f.file_path, f.line_number or 0))
    return templates.TemplateResponse(
        request, "job_detail.html", {"user": user, "repo": repo, "job": job, "findings": findings}
    )
