"""Start page and sign-out."""
from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse, RedirectResponse, Response

from app.auth.dependencies import get_session_token
from app.auth.session import clear_session_cookie, destroy_session
from app.models.user import User
from app.web.deps import optional_user, templates

router = APIRouter()


@router.get("/", summary="Start page")
def home(request: Request, user: User | None = Depends(optional_user)) -> Response:
    # Browsers get the page; other clients keep the small JSON index
    if "text/html" not in request.headers.get("accept", ""):
        return JSONResponse({"message": "Welcome to web2-lab API", "docs": "/docs"},
                            headers={"Vary": "Accept"})
    if user:
        return RedirectResponse("/dashboard", status_code=status.HTTP_303_SEE_OTHER)
    return templates.TemplateResponse(request, "home.html", {"user": None},
                                      headers={"Vary": "Accept"})


@router.post("/logout")
def logout(request: Request) -> Response:
    token = get_session_token(request)
    if token:
        destroy_session(token)
    redirect = RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER)
    clear_session_cookie(redirect)
    return redirect
