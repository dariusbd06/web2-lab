from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.config import Settings, get_settings
from app.db.session import get_db
from app.models.repository import Repository
from app.models.user import User
from app.services.github import GitHubService
from app.services.repositories import (
    RepositoryTaken,
    administered_repos,
    claimable_record,
    connect,
    github_details,
)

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
    """Connect a GitHub repository, generate unique webhook secret, and register GitHub hook.

    The caller needs admin access to `github_repo_id` on GitHub. Name, clone URL and default
    branch are taken from GitHub, not from the request.
    """
    try:
        gh = next(
            (r for r in administered_repos(current_user) if r["id"] == payload.github_repo_id),
            None,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail="Could not reach GitHub"
        ) from exc
    if gh is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You need admin access to this repository on GitHub",
        )
    try:
        existing = claimable_record(db, current_user, gh)
    except RepositoryTaken as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This repository is already connected. Ask your admin for help.",
        ) from exc

    toggles = {k: v for k, v in payload.model_dump().items() if k.startswith("enabled_")}
    repo, _ = connect(db, current_user, settings, {**toggles, **github_details(gh)}, existing)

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
