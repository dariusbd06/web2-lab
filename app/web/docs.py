"""User guide at /docs (DS-011); the Swagger reference lives at /api-docs."""
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, Response

from app.config import Settings, get_settings
from app.models.user import User
from app.web.deps import optional_user, templates

router = APIRouter()

EXAMPLE_CONNECT = {
    "github_repo_id": 123456789,
    "name": "my-project",
    "full_name": "your-username/my-project",
    "clone_url": "https://github.com/your-username/my-project.git",
    "default_branch": "main",
}


@router.get("/docs", response_class=HTMLResponse)
def guide(
    request: Request,
    user: User | None = Depends(optional_user),
    settings: Settings = Depends(get_settings),
) -> Response:
    base_url = (settings.APP_URL or str(request.base_url)).rstrip("/")
    return templates.TemplateResponse(
        request, "docs.html",
        {"user": user, "base_url": base_url,
         "webhook_url": f"{base_url}/api/webhooks/github",
         "example_connect": json.dumps(EXAMPLE_CONNECT, indent=2),
         # Swagger is only mounted in debug mode (app/main.py)
         "advanced_reference": settings.APP_DEBUG},
    )
