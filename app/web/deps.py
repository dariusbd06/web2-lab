import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from fastapi import Depends, HTTPException, Request, status
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.db.session import get_db
from app.models.analysis import AnalysisJob
from app.models.user import User
from app.services.activity import as_utc

templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))

LOGIN_URL = "/auth/github/login"
QUEUE_WARNING_SECONDS = 20


def queue_warning_delay(job: AnalysisJob) -> int:
    """Seconds until a queued job counts as waiting too long; 0 once it does."""
    waited = (datetime.now(timezone.utc) - as_utc(job.queued_at)).total_seconds()
    return max(0, math.ceil(QUEUE_WARNING_SECONDS - waited))


templates.env.globals["queue_warning_delay"] = queue_warning_delay


def page_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Authenticated user for a page; anonymous visitors are sent to the GitHub login."""
    try:
        return get_current_user(request, db)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_401_UNAUTHORIZED:
            raise HTTPException(status_code=status.HTTP_303_SEE_OTHER,
                                headers={"Location": LOGIN_URL}) from exc
        raise


def optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    """The authenticated user on a public page, or None for an anonymous visitor."""
    try:
        return get_current_user(request, db)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_401_UNAUTHORIZED:
            return None
        raise


def page_role(*roles: str) -> Callable[[User], User]:
    """RBAC for pages (D-005): 403 when the role is not allowed."""

    def checker(user: User = Depends(page_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail=f"Role '{user.role}' cannot open this page")
        return user

    return checker
