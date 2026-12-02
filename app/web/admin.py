"""Admin view: user roles and worker job monitoring (D-005)."""
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import get_db
from app.models.analysis import AnalysisJob
from app.models.user import User
from app.services.activity import as_utc
from app.web.deps import page_role, templates

router = APIRouter()

admin_only = page_role("admin")
ROLES = ("developer", "profesor", "admin")


def stuck_after() -> timedelta:
    # A RUNNING job older than this has outlived lint, installs and tests (job_timeout)
    return timedelta(seconds=7 * get_settings().ANALYSIS_TIMEOUT_SECONDS + 60)


@router.get("/admin", response_class=HTMLResponse)
def admin_home(
    request: Request, user: User = Depends(admin_only), db: Session = Depends(get_db)
) -> Response:
    users = db.query(User).order_by(User.username).all()
    jobs = (
        db.query(AnalysisJob)
        .filter(AnalysisJob.status.in_(["QUEUED", "RUNNING"]))
        .order_by(AnalysisJob.id)
        .all()
    )
    now = datetime.now(timezone.utc)
    limit = stuck_after()
    active = [
        {
            "job": j,
            "stuck": j.status == "RUNNING" and j.started_at is not None
            and now - as_utc(j.started_at) > limit,
        }
        for j in jobs
    ]
    return templates.TemplateResponse(
        request, "admin.html",
        {"user": user, "users": users, "active": active, "roles": ROLES,
         "stuck_minutes": int(limit.total_seconds() // 60)},
    )


@router.post("/admin/users/{user_id}/role", response_class=HTMLResponse)
def change_role(
    request: Request,
    user_id: int,
    role: Literal["developer", "profesor", "admin"] = Form(...),
    user: User = Depends(admin_only),
    db: Session = Depends(get_db),
) -> Response:
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if target.id == user.id and role != "admin":
        # Guard against locking the last admin out of /admin
        return templates.TemplateResponse(
            request, "partials/role_form.html",
            {"u": target, "roles": ROLES,
             "error": "You cannot remove your own admin role. Ask another admin to do it."},
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    target.role = role
    db.commit()
    return templates.TemplateResponse(
        request, "partials/role_form.html", {"u": target, "roles": ROLES, "saved": True}
    )
