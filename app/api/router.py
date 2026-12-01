from fastapi import APIRouter

from app.api.badges import router as badges_router
from app.api.classes import router as classes_router
from app.api.health import router as health_router
from app.api.repositories import router as repositories_router
from app.api.webhooks import router as webhooks_router
from app.auth.router import router as auth_router

api_router = APIRouter()

api_router.include_router(health_router, tags=["Health"])
api_router.include_router(auth_router, prefix="/auth", tags=["Auth"])
api_router.include_router(repositories_router, prefix="/repositories", tags=["Repositories"])
api_router.include_router(webhooks_router, prefix="/webhooks", tags=["Webhooks"])
api_router.include_router(badges_router, prefix="/badges", tags=["Badges"])
api_router.include_router(classes_router, prefix="/classes", tags=["Classes"])
