"""Application configuration loaded from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass
from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo

load_dotenv()


@dataclass(frozen=True)
class Settings:
    """Runtime settings for database, FastAPI, and Streamlit client."""

    db_host: str = os.getenv("DB_HOST", "localhost")
    db_port: int = int(os.getenv("DB_PORT", "5432"))
    db_name: str = os.getenv("DB_NAME", "valuehealth")
    db_user: str = os.getenv("DB_USER", "valuehealth")
    db_password: str = os.getenv("DB_PASSWORD", "valuehealth_local")
    database_url: str | None = os.getenv("DATABASE_URL") or None

    api_host: str = os.getenv("API_HOST", "0.0.0.0")
    api_port: int = int(os.getenv("API_PORT", "8000"))
    api_base_url: str = os.getenv("API_BASE_URL", "http://localhost:8000")

    pool_min_size: int = int(os.getenv("DB_POOL_MIN_SIZE", "1"))
    pool_max_size: int = int(os.getenv("DB_POOL_MAX_SIZE", "10"))
    log_level: str = os.getenv("LOG_LEVEL", "INFO")

    @property
    def conninfo(self) -> str:
        """Return a psycopg3 connection string."""
        if self.database_url:
            return self.database_url
        return make_conninfo(
            host=self.db_host,
            port=self.db_port,
            dbname=self.db_name,
            user=self.db_user,
            password=self.db_password,
        )


def get_settings() -> Settings:
    """Build a fresh Settings snapshot from the current environment."""
    return Settings(
        db_host=os.getenv("DB_HOST", "localhost"),
        db_port=int(os.getenv("DB_PORT", "5432")),
        db_name=os.getenv("DB_NAME", "valuehealth"),
        db_user=os.getenv("DB_USER", "valuehealth"),
        db_password=os.getenv("DB_PASSWORD", "valuehealth_local"),
        database_url=os.getenv("DATABASE_URL") or None,
        api_host=os.getenv("API_HOST", "0.0.0.0"),
        api_port=int(os.getenv("API_PORT", "8000")),
        api_base_url=os.getenv("API_BASE_URL", "http://localhost:8000"),
        pool_min_size=int(os.getenv("DB_POOL_MIN_SIZE", "1")),
        pool_max_size=int(os.getenv("DB_POOL_MAX_SIZE", "10")),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
    )
