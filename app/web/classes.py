"""Professor classes and risk dashboard (D-005, D-007, C-004)."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.api.classes import get_class_for
from app.db.session import get_db
from app.models.class_group import ClassGroup, ClassStudent
from app.models.user import User
from app.services.risk import class_report
from app.web.deps import page_role, templates

router = APIRouter()

teacher = page_role("profesor", "admin")


def parse_deadline(value: Optional[str]) -> Optional[datetime]:
    """`datetime-local` form value, read as UTC; empty means no deadline."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail="Invalid deadline") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def back_to(class_id: int) -> RedirectResponse:
    return RedirectResponse(f"/classes/{class_id}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/classes", response_class=HTMLResponse)
def class_list(
    request: Request, user: User = Depends(teacher), db: Session = Depends(get_db)
) -> Response:
    query = db.query(ClassGroup)
    if user.role != "admin":
        query = query.filter(ClassGroup.teacher_id == user.id)
    classes = query.order_by(ClassGroup.name).all()
    return templates.TemplateResponse(request, "classes.html", {"user": user, "classes": classes})


@router.post("/classes")
def create_class(
    name: str = Form(..., min_length=1, max_length=255),
    description: str = Form(""),
    deadline: str = Form(""),
    user: User = Depends(teacher),
    db: Session = Depends(get_db),
) -> Response:
    group = ClassGroup(name=name.strip(), description=description.strip() or None,
                       deadline=parse_deadline(deadline), teacher_id=user.id)
    db.add(group)
    db.commit()
    return back_to(group.id)


@router.get("/classes/{class_id}", response_class=HTMLResponse)
def class_detail(
    request: Request, class_id: int, user: User = Depends(teacher), db: Session = Depends(get_db)
) -> Response:
    group = get_class_for(db, class_id, user)
    rows = class_report(db, group)
    return templates.TemplateResponse(
        request, "class_detail.html", {"user": user, "group": group, "rows": rows}
    )


@router.post("/classes/{class_id}/deadline")
def update_deadline(
    class_id: int,
    deadline: str = Form(""),
    user: User = Depends(teacher),
    db: Session = Depends(get_db),
) -> Response:
    group = get_class_for(db, class_id, user)
    group.deadline = parse_deadline(deadline)
    db.commit()
    return back_to(group.id)


@router.post("/classes/{class_id}/students")
def add_student(
    class_id: int,
    username: str = Form(..., min_length=1),
    user: User = Depends(teacher),
    db: Session = Depends(get_db),
) -> Response:
    group = get_class_for(db, class_id, user)
    student = db.query(User).filter(User.username == username.strip()).first()
    if student is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"No user named '{username.strip()}'")
    if not any(s.user_id == student.id for s in group.students):
        db.add(ClassStudent(class_id=group.id, user_id=student.id))
        db.commit()
    return back_to(group.id)


@router.post("/classes/{class_id}/students/{user_id}/remove")
def remove_student(
    class_id: int, user_id: int, user: User = Depends(teacher), db: Session = Depends(get_db)
) -> Response:
    group = get_class_for(db, class_id, user)
    db.query(ClassStudent).filter(
        ClassStudent.class_id == group.id, ClassStudent.user_id == user_id
    ).delete()
    db.commit()
    return back_to(group.id)
