from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql://agents:agents@localhost:5432/agents"
    redis_url: str = "redis://localhost:6379/0"
    llm_gateway_url: str = "http://localhost:8100"
    agent_api_url: str = "http://localhost:8000"

    data_dir: Path = Path("data")
    sample_data_dir: Path = Path("app/sample_data")
    enable_kaggle_download: bool = False
    reload_data: bool = False

    ingest_max_fundamental_rows: int = Field(default=0, ge=0)
    ingest_max_price_rows: int = Field(default=0, ge=0)
    ingest_max_news_rows: int = Field(default=0, ge=0)
    require_kaggle_data: bool = False

    llm_provider: Literal["stub", "openai"] = "stub"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"
    request_timeout_seconds: float = Field(default=30, gt=0)

    service_name: str = "agent-platform"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
