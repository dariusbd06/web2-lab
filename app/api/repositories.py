import secrets
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.config import Settings, get_settings
from app.db.session import get_db
from app.models.repository import Repository
from app.models.user import User
from app.services.github import GitHubService

router = APIRouter()


class RepositoryConnectRequest(BaseModel):
    github_repo_id: int
    name: str
    full_name: str
    clone_url: str
    default_branch: str = "main"
    enabled_lint: bool = True
    enabled_tests: bool = True
    enabled_complexity: bool = True
    enabled_audit: bool = True
    enabled_secrets: bool = True
    enabled_pr_comments: bool = True


class RepositoryUpdateRequest(BaseModel):
    is_active: Optional[bool] = None
    enabled_lint: Optional[bool] = None
    enabled_tests: Optional[bool] = None
    enabled_complexity: Optional[bool] = None
    enabled_audit: Optional[bool] = None
    enabled_secrets: Optional[bool] = None
    enabled_pr_comments: Optional[bool] = None


@router.get("/github", summary="List GitHub repositories available for connection")
def list_github_repositories(
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    """List available repos for the authenticated user via GitHub API."""
    service = GitHubService(access_token=current_user.github_access_token)
    return service.list_user_repos()


@router.get("", summary="List connected repositories in web2-lab")
def list_connected_repositories(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """List repositories connected by the authenticated user."""
    repos = db.query(Repository).filter(
        Repository.owner_id == current_user.id,
        Repository.is_active.is_(True),
    ).all()

    return [
        {
            "id": r.id,
            "github_repo_id": r.github_repo_id,
            "name": r.name,
            "full_name": r.full_name,
            "clone_url": r.clone_url,
            "default_branch": r.default_branch,
            "is_active": r.is_active,
            "enabled_lint": r.enabled_lint,
            "enabled_tests": r.enabled_tests,
            "enabled_complexity": r.enabled_complexity,
            "enabled_audit": r.enabled_audit,
            "enabled_secrets": r.enabled_secrets,
            "enabled_pr_comments": r.enabled_pr_comments,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in repos
    ]


@router.post("/connect", summary="Connect repository and setup webhook (C-005)")
def connect_repository(
    payload: RepositoryConnectRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Dict[str, Any]:
    """Connect a GitHub repository, generate unique webhook secret, and register GitHub hook."""
    # Check if already connected by this user
    existing = db.query(Repository).filter(
        Repository.full_name == payload.full_name,
    ).first()

    webhook_secret = secrets.token_hex(24)
    base_url = f"http://{settings.APP_HOST}:{settings.APP_PORT}"
    webhook_url = f"{base_url}/api/webhooks/github"

    # Call GitHub API to register webhook (C-005)
    gh_service = GitHubService(access_token=current_user.github_access_token)
    hook_id = gh_service.create_repo_webhook(
        full_name=payload.full_name,
        webhook_url=webhook_url,
        webhook_secret=webhook_secret,
    )

    if existing:
        existing.name = payload.name
        existing.clone_url = payload.clone_url
        existing.default_branch = payload.default_branch
        existing.owner_id = current_user.id
        existing.webhook_secret = webhook_secret
        existing.github_hook_id = hook_id or existing.github_hook_id
        existing.is_active = True
        existing.enabled_lint = payload.enabled_lint
        existing.enabled_tests = payload.enabled_tests
        existing.enabled_complexity = payload.enabled_complexity
        existing.enabled_audit = payload.enabled_audit
        existing.enabled_secrets = payload.enabled_secrets
        existing.enabled_pr_comments = payload.enabled_pr_comments
        repo = existing
    else:
        repo = Repository(
            github_repo_id=payload.github_repo_id,
            name=payload.name,
            full_name=payload.full_name,
            clone_url=payload.clone_url,
            default_branch=payload.default_branch,
            owner_id=current_user.id,
            webhook_secret=webhook_secret,
            github_hook_id=hook_id,
            is_active=True,
            enabled_lint=payload.enabled_lint,
            enabled_tests=payload.enabled_tests,
            enabled_complexity=payload.enabled_complexity,
            enabled_audit=payload.enabled_audit,
            enabled_secrets=payload.enabled_secrets,
            enabled_pr_comments=payload.enabled_pr_comments,
        )
        db.add(repo)

    db.commit()
    db.refresh(repo)

    return {
        "status": "connected",
        "repository_id": repo.id,
        "full_name": repo.full_name,
        "github_hook_id": repo.github_hook_id,
        "is_active": repo.is_active,
    }


@router.patch("/{repo_id}", summary="Update repository check toggles")
def update_repository(
    repo_id: int,
    payload: RepositoryUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Update check settings for a repository."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")

    if repo.owner_id != current_user.id and current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission denied")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(repo, field, value)

    db.commit()
    db.refresh(repo)

    return {
        "status": "updated",
        "repository_id": repo.id,
        "is_active": repo.is_active,
        "enabled_lint": repo.enabled_lint,
        "enabled_tests": repo.enabled_tests,
        "enabled_complexity": repo.enabled_complexity,
        "enabled_audit": repo.enabled_audit,
        "enabled_secrets": repo.enabled_secrets,
        "enabled_pr_comments": repo.enabled_pr_comments,
    }


@router.delete("/{repo_id}", summary="Disconnect repository and delete GitHub webhook")
def disconnect_repository(
    repo_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, str]:
    """Disconnect repository and delete registered webhook on GitHub."""
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")

    if repo.owner_id != current_user.id and current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission denied")

    # Delete GitHub webhook if hook_id exists
    if repo.github_hook_id:
        gh_service = GitHubService(access_token=current_user.github_access_token)
        gh_service.delete_repo_webhook(full_name=repo.full_name, hook_id=repo.github_hook_id)

    repo.is_active = False
    repo.github_hook_id = None
    db.commit()

    return {"message": f"Repository {repo.full_name} disconnected successfully"}
