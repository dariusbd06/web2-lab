"""Commit activity from push webhooks (D-006). Activity is counted in commits, never lines."""
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence

from sqlalchemy.orm import Session

from app.models.commit_event import CommitEvent

logger = logging.getLogger(__name__)


def as_utc(value: datetime) -> datetime:
    """Normalise a datetime to aware UTC (SQLite returns naive values)."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def record_push_commits(db: Session, repository_id: int, commits: Iterable[Any]) -> int:
    """Store each push commit once per (repository, SHA). Malformed entries are skipped.

    Returns the number of new rows; the caller commits.
    """
    parsed: Dict[str, datetime] = {}
    for c in commits:
        if not isinstance(c, dict):
            continue
        sha, ts = c.get("id"), c.get("timestamp")
        if not isinstance(sha, str) or not sha or not isinstance(ts, str):
            continue
        try:
            parsed[sha[:40]] = as_utc(datetime.fromisoformat(ts.replace("Z", "+00:00")))
        except ValueError:
            logger.debug("Skipping commit %s with bad timestamp", sha[:7])

    if not parsed:
        return 0
    existing = {
        sha for (sha,) in db.query(CommitEvent.commit_sha).filter(
            CommitEvent.repository_id == repository_id,
            CommitEvent.commit_sha.in_(list(parsed)),
        )
    }
    new = [
        CommitEvent(repository_id=repository_id, commit_sha=sha, committed_at=ts)
        for sha, ts in parsed.items()
        if sha not in existing
    ]
    db.add_all(new)
    return len(new)


def commit_times(db: Session, repository_ids: Sequence[int]) -> List[datetime]:
    if not repository_ids:
        return []
    rows = db.query(CommitEvent.committed_at).filter(
        CommitEvent.repository_id.in_(list(repository_ids))
    )
    return [as_utc(t) for (t,) in rows]


def weekly_commit_counts(
    db: Session,
    repository_ids: Sequence[int],
    weeks: int = 12,
    now: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Commits per ISO week (Monday start, UTC) for the last `weeks` weeks, oldest first."""
    current = as_utc(now or datetime.now(timezone.utc)).date()
    this_monday = current - timedelta(days=current.weekday())
    starts: List[date] = [this_monday - timedelta(weeks=w) for w in range(weeks - 1, -1, -1)]
    counts = {s: 0 for s in starts}
    for t in commit_times(db, repository_ids):
        d = t.date()
        monday = d - timedelta(days=d.weekday())
        if monday in counts:
            counts[monday] += 1
    return [{"week_start": s.isoformat(), "commits": counts[s]} for s in starts]
