"""Public developer portfolio /u/{username} (D-009)."""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.session import get_db
from app.models.analysis import AnalysisJob
from app.models.repository import Repository
from app.models.user import User
from app.services.activity import weekly_commit_counts
from app.web.deps import optional_user, templates

router = APIRouter()


@router.get("/u/{username}", response_class=HTMLResponse)
def portfolio(
    request: Request,
    username: str,
    user: User | None = Depends(optional_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    owner = db.query(User).filter(User.username == username).first()
    if owner is None or not owner.portfolio_public:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Portfolio not found")

    repos = (
        db.query(Repository)
        .filter(
            Repository.owner_id == owner.id,
            Repository.is_active.is_(True),
            Repository.is_public_portfolio.is_(True),
        )
        .order_by(Repository.full_name)
        .all()
    )
    projects = []
    stack: set[str] = set()
    for repo in repos:
        job = (
            db.query(AnalysisJob)
            .filter(AnalysisJob.repository_id == repo.id, AnalysisJob.status == "COMPLETED")
            .order_by(AnalysisJob.id.desc())
            .first()
        )
        languages = list((job.metrics or {}).get("languages", [])) if job else []
        stack.update(languages)
        projects.append({"repo": repo, "languages": languages})

    activity = weekly_commit_counts(db, [r.id for r in repos], weeks=12)
    return templates.TemplateResponse(
        request, "portfolio.html",
        {"badge_base": settings.external_url or str(request.base_url).rstrip("/"),
         "user": user, "owner": owner, "projects": projects, "stack": sorted(stack),
         "activity": activity, "total_commits": sum(w["commits"] for w in activity)},
    )
