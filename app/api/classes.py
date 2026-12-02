"""Class performance export (C-004)."""
import csv
import io
import json
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.auth.dependencies import require_role
from app.db.session import get_db
from app.models.class_group import ClassGroup
from app.models.user import User
from app.services.risk import class_report

router = APIRouter()

CSV_COLUMNS = ["username", "repository_count", "avg_score", "secret_detected", "zero_tests",
               "cramming", "risk_signals", "alert_count", "tests_could_not_run"]


def get_class_for(db: Session, class_id: int, user: User) -> ClassGroup:
    """The class if `user` teaches it or is admin (D-005); 404 / 403 otherwise."""
    group = db.get(ClassGroup, class_id)
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class not found")
    if user.role != "admin" and group.teacher_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not your class")
    return group


@router.get("/{class_id}/export", summary="Export class report as CSV or JSON (C-004)")
def export_class(
    class_id: int,
    format: Literal["csv", "json"] = Query(...),
    user: User = Depends(require_role("profesor", "admin")),
    db: Session = Depends(get_db),
) -> Response:
    group = get_class_for(db, class_id, user)
    rows = class_report(db, group)
    filename = f"class_{group.id}_report.{format}"
    disposition = {"Content-Disposition": f'attachment; filename="{filename}"'}

    if format == "json":
        body = {
            "class_id": group.id,
            "class_name": group.name,
            "deadline": group.deadline.isoformat() if group.deadline else None,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "students": rows,
        }
        return Response(json.dumps(body), media_type="application/json", headers=disposition)

    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    for r in rows:
        writer.writerow({
            "username": r["username"],
            "repository_count": r["repository_count"],
            "avg_score": "" if r["avg_score"] is None else r["avg_score"],
            "secret_detected": "secret_detected" in r["risk_signals"],
            "zero_tests": "zero_tests" in r["risk_signals"],
            "cramming": "cramming" in r["risk_signals"],
            "risk_signals": ";".join(r["risk_signals"]),
            "alert_count": r["alert_count"],
            "tests_could_not_run": "tests_could_not_run" in r["risk_signals"],
        })
    return Response(out.getvalue(), media_type="text/csv", headers=disposition)
