from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.repository import Repository


class CommitEvent(Base):
    """One commit received in a push webhook (D-006). Activity is counted in commits."""

    __tablename__ = "commit_events"
    __table_args__ = (
        UniqueConstraint("repository_id", "commit_sha", name="uq_commit_event_repo_sha"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    commit_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    committed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )

    repository: Mapped["Repository"] = relationship("Repository", back_populates="commit_events")

    def __repr__(self) -> str:
        return f"<CommitEvent repo_id={self.repository_id} sha={self.commit_sha[:7]}>"
