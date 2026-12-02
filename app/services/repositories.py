"""Connecting a repository: used by the API and by the /dashboard dialog (C-005)."""
import secrets
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.config import Settings
from app.models.repository import Repository
from app.models.user import User
from app.services.github import GitHubService


def find_repository(db: Session, github_repo_id: int, full_name: str) -> Optional[Repository]:
    return (
        db.query(Repository).filter(Repository.github_repo_id == github_repo_id).first()
        or db.query(Repository).filter(Repository.full_name == full_name).first()
    )


def connect(
    db: Session,
    user: User,
    settings: Settings,
    details: Dict[str, Any],
    existing: Optional[Repository],
) -> tuple[Repository, bool]:
    """Create or reactivate a repository and register its GitHub webhook.

    `details` holds Repository columns; columns left out keep their current value.
    Returns the repository and whether GitHub accepted the new webhook.
    """
    webhook_secret = secrets.token_hex(24)
    hook_id = GitHubService(access_token=user.github_access_token).create_repo_webhook(
        full_name=details["full_name"],
        webhook_url=f"{settings.public_url}/api/webhooks/github",
        webhook_secret=webhook_secret,
    )

    repo = existing or Repository()
    for field, value in details.items():
        setattr(repo, field, value)
    repo.owner_id = user.id
    repo.is_active = True
    if hook_id:
        repo.github_hook_id = hook_id
        repo.webhook_secret = webhook_secret
    elif not repo.webhook_secret:
        # An older webhook keeps signing with the old secret, so only fill a missing one
        repo.webhook_secret = webhook_secret
    if existing is None:
        db.add(repo)
    db.commit()
    db.refresh(repo)
    return repo, hook_id is not None
