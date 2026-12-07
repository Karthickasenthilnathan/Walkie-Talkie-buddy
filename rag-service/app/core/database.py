
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.config import settings


engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def set_user_context(db, user_id: UUID):
    db.execute(
        text("""
            SELECT set_config(
                'app.current_user_id',
                :user_id,
                true
            )
        """),
        {"user_id": str(user_id)}
    )
