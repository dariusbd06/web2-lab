"""Developer dashboard: repositories, check toggles, history, trends."""
import httpx
from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.session import get_db
from app.models.analysis import AnalysisJob
from app.models.class_group import ClassGroup, ClassStudent
from app.models.repository import Repository
from app.models.user import User
from app.services.analysis_queue import queue_analysis
from app.services.analytics import get_repo_trend_timeline
from app.services.repositories import (
    RepositoryTaken,
    administered_repos,
    claimable_record,
    connect,
    disconnect,
    github_details,
)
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

CONNECT_ERRORS = {
    "unavailable": "That repository is not available. You need admin access to it on GitHub.",
    "taken": "That repository is already connected. Ask your admin for help.",
    "github": "Could not reach GitHub. Try again in a moment.",
}


def owned_repo(db: Session, repo_id: int, user: User) -> Repository:
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    if repo.owner_id != user.id and user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission denied")
    return repo


def viewable_repo(db: Session, repo_id: int, user: User) -> Repository:
    """A repository `user` may read: their own, any for an admin, or (D-016) a connected
    repository of a student in a class they teach. Changing it still needs `owned_repo`."""
    repo = db.get(Repository, repo_id)
    if repo is not None and user.role == "profesor" and repo.owner_id != user.id and repo.is_active:
        teaches_owner = (
            db.query(ClassStudent.id)
            .join(ClassGroup, ClassStudent.class_id == ClassGroup.id)
            .filter(ClassGroup.teacher_id == user.id, ClassStudent.user_id == repo.owner_id)
            .first()
        )
        if teaches_owner:
            return repo
    return owned_repo(db, repo_id, user)


def latest_job(db: Session, repo_id: int, completed: bool = False) -> AnalysisJob | None:
    query = db.query(AnalysisJob).filter(AnalysisJob.repository_id == repo_id)
    if completed:
        query = query.filter(AnalysisJob.status == "COMPLETED")
    return query.order_by(AnalysisJob.id.desc()).first()


def _own_inactive(db: Session, user: User, repo_id: int | None) -> Repository | None:
    repo = db.get(Repository, repo_id) if repo_id else None
    if repo is None or repo.is_active or repo.owner_id != user.id:
        return None
    return repo


def rerun_source(db: Session, repo: Repository) -> AnalysisJob | None:
    """The completed analysis of the default branch that "Re-run analysis" repeats."""
    return (
        db.query(AnalysisJob)
        .filter(
            AnalysisJob.repository_id == repo.id,
            AnalysisJob.branch == repo.default_branch,
            AnalysisJob.status == "COMPLETED",
        )
        .order_by(AnalysisJob.id.desc())
        .first()
    )


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard(
    request: Request,
    connected: int | None = None,
    webhook: str | None = None,
    connect_error: str | None = None,
    disconnected: int | None = None,
    hook: str | None = None,
    user: User = Depends(page_user),
    db: Session = Depends(get_db),
) -> Response:
    repos = (
        db.query(Repository)
        .filter(Repository.owner_id == user.id, Repository.is_active.is_(True))
        .order_by(Repository.full_name)
        .all()
    )
    rows = [
        {"repo": r, "job": latest_job(db, r.id), "scored": latest_job(db, r.id, completed=True),
         "can_rerun": rerun_source(db, r) is not None}
        for r in repos
    ]
    return templates.TemplateResponse(
        request, "dashboard.html",
        {"user": user, "rows": rows, "toggles": TOGGLES,
         "connected": next((r for r in repos if r.id == connected), None),
         "webhook_missing": webhook == "missing",
         "disconnected": _own_inactive(db, user, disconnected),
         "hook_left": hook == "left",
         "connect_error": CONNECT_ERRORS.get(connect_error or "")},
    )


@router.get("/dashboard/connect", response_class=HTMLResponse)
def connect_list(
    request: Request, user: User = Depends(page_user), db: Session = Depends(get_db)
) -> Response:
    """Dialog content: the repositories this user can connect."""
    error = None
    items = []
    try:
        for gh in administered_repos(user):
            try:
                repo = claimable_record(db, user, gh)
            except RepositoryTaken:
                state = "taken"
            else:
                if repo and repo.is_active and repo.owner_id == user.id:
                    state = "connected" if repo.github_hook_id else "retry"
                else:
                    state = "available"
            items.append({"id": gh["id"], "full_name": gh["full_name"],
                          "private": gh.get("private", False), "state": state})
    except httpx.HTTPError:
        error = CONNECT_ERRORS["github"]
    # Always 200: HTMX does not swap error responses into the dialog
    return templates.TemplateResponse(
        request, "partials/connect_list.html", {"items": items, "error": error}
    )


@router.post("/dashboard/connect")
def connect_from_dashboard(
    github_repo_id: int = Form(...),
    user: User = Depends(page_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    def back(query: str) -> RedirectResponse:
        return RedirectResponse(f"/dashboard?{query}", status_code=status.HTTP_303_SEE_OTHER)

    try:
        # Only the id comes from the browser; every other detail comes from GitHub
        gh = next((r for r in administered_repos(user) if r["id"] == github_repo_id), None)
        if gh is None:
            return back("connect_error=unavailable")
        existing = claimable_record(db, user, gh)
        repo, hook_added = connect(db, user, settings, github_details(gh), existing)
    except RepositoryTaken:
        return back("connect_error=taken")
    except httpx.HTTPError:
        return back("connect_error=github")
    return back(f"connected={repo.id}" + ("" if hook_added else "&webhook=missing"))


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
    request: Request,
    repo_id: int,
    user: User = Depends(page_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    repo = viewable_repo(db, repo_id, user)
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
        {"user": user, "repo": repo, "jobs": jobs, "timeline": timeline,
         "read_only": repo.owner_id != user.id and user.role != "admin",
         "badge_base": settings.external_url or str(request.base_url).rstrip("/")},
    )


@router.post("/dashboard/repos/{repo_id}/analyze")
def trigger_analysis(
    repo_id: int, user: User = Depends(page_user), db: Session = Depends(get_db)
) -> Response:
    """Re-run the analysis of the latest analysed commit on the default branch."""
    repo = owned_repo(db, repo_id, user)
    last = rerun_source(db, repo)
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
    repo = viewable_repo(db, job.repository_id, user)
    findings = sorted(job.findings, key=lambda f: (f.category, f.file_path, f.line_number or 0))
    return templates.TemplateResponse(
        request, "job_detail.html", {"user": user, "repo": repo, "job": job, "findings": findings}
    )


@router.post("/dashboard/repos/{repo_id}/disconnect")
def disconnect_from_dashboard(
    repo_id: int, user: User = Depends(page_user), db: Session = Depends(get_db)
) -> Response:
    repo = owned_repo(db, repo_id, user)
    removed = disconnect(db, user, repo)
    query = f"disconnected={repo.id}" + ("" if removed else "&hook=left")
    return RedirectResponse(f"/dashboard?{query}", status_code=status.HTTP_303_SEE_OTHER)

