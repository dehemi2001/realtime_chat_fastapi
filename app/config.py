from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    PROJECT_TITLE: str = "Real-time Chat"
    SECRET_KEY: str = "dev-insecure-secret-key-change-me"
    DEBUG: bool = True
    BASE_URL: str = "http://127.0.0.1:8000"

    # Database
    DB_ENGINE: Literal["sqlite", "postgresql"] = "sqlite"
    SQLITE_PATH: str = "db.sqlite3"
    DB_NAME: str = "realtime_chat_fastapi"
    DB_USER: str = "master"
    DB_PASSWORD: str = ""
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DATABASE_URL: str | None = None

    # Static & Media
    STATIC_DIR: Path = BASE_DIR / "static"
    MEDIA_DIR: Path = BASE_DIR / "media"
    TEMPLATES_DIR: Path = BASE_DIR / "templates"

    # Email (SMTP)
    EMAIL_HOST: str = "smtp.gmail.com"
    EMAIL_PORT: int = 587
    EMAIL_USE_TLS: bool = True
    EMAIL_ADDRESS: str = ""
    EMAIL_HOST_PASSWORD: str = ""
    EMAIL_FROM_NAME: str = "Real-Time Chat"

    # Cloudflare Turnstile
    TURNSTILE_SITE_KEY: str = ""
    TURNSTILE_SECRET_KEY: str = ""

    # Session & Upload limits
    SESSION_COOKIE_NAME: str = "session"
    SESSION_MAX_AGE: int = 60 * 60 * 24 * 14  # 14 days
    MAX_UPLOAD_SIZE_MB: int = 10

    @property
    def async_database_url(self) -> str:
        if self.DATABASE_URL:
            return self.DATABASE_URL
        if self.DB_ENGINE == "postgresql":
            user = quote_plus(self.DB_USER)
            password = quote_plus(self.DB_PASSWORD)
            return (
                f"postgresql+asyncpg://{user}:{password}"
                f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
            )
        db_path = Path(self.SQLITE_PATH)
        if not db_path.is_absolute():
            db_path = BASE_DIR / db_path
        return f"sqlite+aiosqlite:///{db_path.as_posix()}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
