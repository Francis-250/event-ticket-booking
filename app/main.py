from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.routers.router import api_router
from app.core.config import settings


app = FastAPI(title=settings.app_name)
if settings.cors_origin_list:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
app.include_router(api_router, prefix=settings.api_v1_prefix)


@app.get("/", tags=["health"])
def root() -> dict[str, str]:
    return {"message": f"Welcome to {settings.app_name}"}
