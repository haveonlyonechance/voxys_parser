from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    database_url: str = Field(
        description="SQLAlchemy URL, например postgresql+psycopg://user:pass@host:5432/dbname",
    )

    max_concurrency: int = Field(default=3, ge=1, le=20)
    request_delay: float = Field(default=1.5, ge=0.0)

    retry_max_attempts: int = Field(default=4, ge=1)
    retry_backoff_base: float = Field(default=2.0, gt=0)
    retry_backoff_max: float = Field(default=30.0, gt=0)

    browser_headless: bool = Field(default=False)

    # Старое поле это одна строка, оставлено для обратной совместимости
    proxy_url: str = Field(default="")

    # Новое поле это список прокси через запятую, например:
    # PROXY_URLS=http://user:pass@1.2.3.4:8080,http://user:pass@5.6.7.8:8080
    # Если не задано -> фолбэк на proxy_url
    proxy_urls: list[str] = Field(default_factory=list)

    @field_validator("proxy_urls", mode="before")
    @classmethod
    def parse_proxy_urls(cls, v: str | list | None) -> list[str]:
        if not v:
            return []
        if isinstance(v, list):
            return [p.strip() for p in v if p.strip()]
        return [p.strip() for p in v.split(",") if p.strip()]

    def get_proxy_list(self) -> list[str]:
        """Возвращает список прокси. proxy_urls приоритетнее proxy_url"""
        if self.proxy_urls:
            return self.proxy_urls
        if self.proxy_url:
            return [self.proxy_url]
        return []

    log_level: str = Field(default="INFO")
    log_file: Path = Field(default=Path("./logs/parser.log"))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()