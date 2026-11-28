
from fastapi import APIRouter
from sqlalchemy import text

from app.core.database import engine
from app.core.redis import redis_client

router = APIRouter()


@router.get("/health")
async def health_check():

    database_status = "connected"
    redis_status = "connected"

    
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    except Exception as exc:
        print(f"Database connection failed: {type(exc).__name__}: {exc}")
        database_status = "disconnected"

    
    try:
        await redis_client.ping()

    except Exception as exc:
        print(f"Redis connection failed: {type(exc).__name__}: {exc}")
        redis_status = "disconnected"

    overall_status = (
        "healthy"
        if database_status == "connected"
        and redis_status == "connected"
        else "unhealthy"
    )

    return {
        "status": overall_status,
        "database": database_status,
        "redis": redis_status
    }
