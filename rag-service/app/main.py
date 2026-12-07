from fastapi import FastAPI

from app.api.check import router as health_router
from app.api.internal import router as internal_router
from app.core.config import settings

app = FastAPI(title=settings.APP_NAME)

app.include_router(health_router)
app.include_router(internal_router, prefix="/internal")
#app.include_router(intern)