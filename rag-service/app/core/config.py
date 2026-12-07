
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "Walkie Talkie RAG Service"
    APP_ENV: str = "development"
    DATABASE_URL: str
    REDIS_URL: str
    INTERNAL_SERVICE_TOKEN: str
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True
    )
    CELERY_BROKER_URL: str
    WORKER_DATABASE_URL: str
    GITHUB_APP_ID: int
    GITHUB_CLIENT_ID: str
    GITHUB_PRIVATE_KEY_PATH: str
    GITHUB_WEBHOOK_SECRET: str
    GEMINI_API_KEY: str | None = None
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"


settings = Settings()
