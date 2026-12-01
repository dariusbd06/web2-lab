from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.user import User


class ClassGroup(Base):
    """Class or student group managed by a Profesor (D-005, C-004)."""

    __tablename__ = "classes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # D-007: the 48h cramming window ends here (or at "now" when null)
    deadline: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    teacher_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    teacher: Mapped["User"] = relationship("User", back_populates="taught_classes")
    students: Mapped[List["ClassStudent"]] = relationship(
        "ClassStudent",
        back_populates="class_group",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<ClassGroup id={self.id} name={self.name} teacher_id={self.teacher_id}>"


class ClassStudent(Base):
    """Association model linking a student user to a ClassGroup."""

    __tablename__ = "class_students"
    __table_args__ = (
        UniqueConstraint("class_id", "user_id", name="uq_class_student"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    class_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("classes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Relationships
    class_group: Mapped["ClassGroup"] = relationship("ClassGroup", back_populates="students")
    student: Mapped["User"] = relationship("User", back_populates="enrolled_classes")

    def __repr__(self) -> str:
        return f"<ClassStudent class_id={self.class_id} user_id={self.user_id}>"
