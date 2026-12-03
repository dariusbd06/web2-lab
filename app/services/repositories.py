"""Connecting a repository: used by the API and by the /dashboard dialog (C-005)."""
import secrets
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.config import Settings
from app.models.repository import Repository
from app.models.user import User
from app.services.github import GitHubService


class RepositoryTaken(Exception):
    """The record belongs to another user, or two records claim the same repository."""


def administered_repos(user: User) -> List[Dict[str, Any]]:
    """The user's GitHub repositories they may add a webhook to.

    This is the proof of access: never trust repository details sent by the caller.
    """
    repos = GitHubService(access_token=user.github_access_token).list_user_repos()
    return [r for r in repos if r.get("permissions", {}).get("admin")]


def github_details(gh: Dict[str, Any]) -> Dict[str, Any]:
    """Repository columns, as GitHub reports them."""
    return {"github_repo_id": gh["id"], "name": gh["name"], "full_name": gh["full_name"],
            "clone_url": gh["clone_url"], "default_branch": gh.get("default_branch") or "main"}


def claimable_record(db: Session, user: User, gh: Dict[str, Any]) -> Optional[Repository]:
    """The existing record `user` may reuse for this GitHub repository, or None for a new one.

    Webhook-created stubs have no secret and disconnected repositories are inactive: both are
    free. An active repository of another user is not, whatever access `user` has on GitHub.
    """
    matches = (
        db.query(Repository)
        .filter(or_(Repository.github_repo_id == gh["id"], Repository.full_name == gh["full_name"]))
        .all()
    )
    if len(matches) > 1 or any(
        r.owner_id != user.id and r.is_active and r.webhook_secret for r in matches
    ):
        raise RepositoryTaken(gh["full_name"])
    return matches[0] if matches else None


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


def disconnect(db: Session, user: User, repo: Repository) -> bool:
    """Deactivate a repository and delete its GitHub webhook.

    Returns False when the webhook could not be deleted and is left on GitHub.
    """
    removed = True
    if repo.github_hook_id:
        service = GitHubService(access_token=user.github_access_token)
        try:
            removed = service.delete_repo_webhook(
                full_name=repo.full_name, hook_id=repo.github_hook_id
            )
        except httpx.HTTPError:
            removed = False
    repo.is_active = False
    repo.github_hook_id = None
    db.commit()
    return removed

