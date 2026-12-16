from fastapi import APIRouter

from app.routers import ai, items

api_router = APIRouter()
api_router.include_router(items.router, prefix="/items", tags=["items"])
api_router.include_router(ai.router, prefix="/ai", tags=["ai"])
