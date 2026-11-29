import json
import secrets
from typing import Any, Dict, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user, get_session_token
from app.auth.session import (
    clear_session_cookie,
    create_session,
    destroy_session,
    set_session_cookie,
)
from app.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.worker.redis import get_redis_client

router = APIRouter()


@router.get("/github/login", summary="Initiate GitHub OAuth login")
def github_login(
    redirect_uri: Optional[str] = None,
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    """Generate CSRF state and redirect user to GitHub OAuth login."""
    state = secrets.token_urlsafe(32)
    redis_client = get_redis_client()
    redis_client.set(f"oauth_state:{state}", 1, ex=600)

    cb_url = redirect_uri or f"http://{settings.APP_HOST}:{settings.APP_PORT}/auth/github/callback"
    oauth_url = (
        f"https://github.com/login/oauth/authorize?"
        f"client_id={settings.GITHUB_CLIENT_ID}&"
        f"redirect_uri={cb_url}&"
        f"scope=read:user,user:email,repo,write:repo_hook&"
        f"state={state}"
    )
    return RedirectResponse(url=oauth_url, status_code=status.HTTP_302_FOUND)


@router.get("/github/callback", summary="GitHub OAuth callback (C-002)")
def github_callback(
    code: str = Query(..., description="Authorization code from GitHub"),
    state: str = Query(..., description="CSRF state token"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Any:
    """Exchange code for GitHub access token and create/update User session (C-002)."""
    redis_client = get_redis_client()
    state_key = f"oauth_state:{state}"
    if not redis_client.get(state_key):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired OAuth state parameter",
        )
    redis_client.delete(state_key)

    # In testing mode without real GitHub credentials, provide mock exchange if configured
    if settings.APP_ENV == "testing" and code.startswith("mock_"):
        github_id = 9999
        username = "mock-tester"
        email = "mock@example.com"
        avatar_url = "https://avatars.githubusercontent.com/u/9999"
        access_token = "mock_access_token_123"
    else:
        # Real GitHub exchange
        token_url = "https://github.com/login/oauth/access_token"
        headers = {"Accept": "application/json"}
        payload = {
            "client_id": settings.GITHUB_CLIENT_ID,
            "client_secret": settings.GITHUB_CLIENT_SECRET,
            "code": code,
            "state": state,
        }
        with httpx.Client(timeout=10.0) as client:
            token_resp = client.post(token_url, json=payload, headers=headers)
            if token_resp.status_code != 200 or "access_token" not in token_resp.json():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Failed to exchange GitHub authorization code",
                )
            access_token = token_resp.json()["access_token"]

            user_resp = client.get(
                "https://api.github.com/user",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if user_resp.status_code != 200:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Failed to fetch user profile from GitHub",
                )
            user_data = user_resp.json()
            github_id = user_data["id"]
            username = user_data["login"]
            email = user_data.get("email")
            avatar_url = user_data.get("avatar_url")

    # Upsert user in database
    user = db.query(User).filter(User.github_id == github_id).first()
    if not user:
        user = User(
            github_id=github_id,
            username=username,
            email=email,
            avatar_url=avatar_url,
            github_access_token=access_token,
            role="developer",
        )
        db.add(user)
    else:
        user.username = username
        user.email = email or user.email
        user.avatar_url = avatar_url or user.avatar_url
        user.github_access_token = access_token

    db.commit()
    db.refresh(user)

    # Issue session
    session_token = create_session(user_id=user.id, role=user.role)

    # Set cookie on redirect response
    redirect = RedirectResponse(url="/dashboard", status_code=status.HTTP_302_FOUND)
    set_session_cookie(redirect, session_token)
    return redirect


@router.get("/me", summary="Get authenticated user information")
def get_me(current_user: User = Depends(get_current_user)) -> Dict[str, Any]:
    """Return profile of the authenticated user."""
    return {
        "id": current_user.id,
        "github_id": current_user.github_id,
        "username": current_user.username,
        "email": current_user.email,
        "avatar_url": current_user.avatar_url,
        "role": current_user.role,
    }


@router.post("/logout", summary="Log out user and destroy session")
def logout(
    request: Request,
    current_user: User = Depends(get_current_user),
) -> Dict[str, str]:
    """Destroy session and remove cookie."""
    token = get_session_token(request)
    if token:
        destroy_session(token)

    resp = Response(
        content=json.dumps({"message": "Successfully logged out"}),
        media_type="application/json",
    )
    clear_session_cookie(resp)
    return {"message": "Successfully logged out"}
