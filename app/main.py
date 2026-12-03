from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse

from app.api.health import router as health_router
from app.api.router import api_router
from app.auth.router import router as auth_router
from app.config import get_settings
from app.security import SECURITY_HEADERS, SecurityHeadersMiddleware
from app.web.admin import router as admin_pages
from app.web.classes import router as class_pages
from app.web.dashboard import router as dashboard_pages
from app.web.docs import router as docs_pages
from app.web.home import router as home_pages
from app.web.portfolio import router as portfolio_pages

settings = get_settings()

app = FastAPI(
    title="web2-lab",
    description="Automated Code Review & Educational Portfolio (P29)",
    version="0.1.0",
    # /docs is the user guide (app/web/docs.py); Swagger is the advanced reference
    docs_url="/api-docs" if settings.APP_DEBUG else None,
    openapi_url="/openapi.json" if settings.APP_DEBUG else None,
    swagger_ui_oauth2_redirect_url="/api-docs/oauth2-redirect",
    redoc_url="/redoc" if settings.APP_DEBUG else None,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if settings.APP_DEBUG else [],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Added last, so it wraps every other middleware (CORS preflights included)
app.add_middleware(SecurityHeadersMiddleware)


@app.exception_handler(Exception)
def unhandled_error(request: Request, exc: Exception) -> PlainTextResponse:
    # Starlette sends this response outside the middleware stack; the error is still logged
    return PlainTextResponse("Internal Server Error", status_code=500, headers=SECURITY_HEADERS)


# Root-level health check
app.include_router(health_router, tags=["Health"])

# Root-level auth routes for OAuth callback compatibility (C-002: GET /auth/github/callback)
app.include_router(auth_router, prefix="/auth", tags=["Auth"])

# API router
app.include_router(api_router, prefix="/api")

# Server-rendered pages (Jinja2 + HTMX, D-001)
for pages in (home_pages, dashboard_pages, portfolio_pages, class_pages, admin_pages, docs_pages):
    app.include_router(pages, tags=["Pages"], include_in_schema=False)
