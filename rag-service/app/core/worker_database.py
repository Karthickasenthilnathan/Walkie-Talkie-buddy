from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.config import settings

worker_engine = create_engine(
    settings.WORKER_DATABASE_URL,
    pool_pre_ping=True,
)

WorkerSessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=worker_engine,
    expire_on_commit=False,
)


def get_worker_db():
    db = WorkerSessionLocal()
    try:
        yield db
    finally:
        db.close()