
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


settings = Settings()
