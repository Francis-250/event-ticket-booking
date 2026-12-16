from fastapi import APIRouter

from app.routers import ai

api_router = APIRouter()
api_router.include_router(ai.router, prefix="/ai", tags=["ai"])
