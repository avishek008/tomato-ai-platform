from decimal import Decimal
from typing import Literal

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):

    # Application settings
    app_name: str = "Tomato AI Platform"
    app_env: str = "development"
    debug: bool = False

    # PostgreSQL settings
    db_host: str = "127.0.0.1"
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = "tomato_ai"
    db_user: str = "tomato_app"
    db_password: SecretStr = Field(min_length=1)

    # Redis settings
    redis_url: str = "redis://localhost:6379/0"

    # Gateway settings
    gateway_host: str = "127.0.0.1"
    gateway_port: int = 8000

    # Control plane settings
    control_plane_port: int = 8001

    # LLM provider settings

    openai_api_key: SecretStr = SecretStr("")

    groq_api_key: SecretStr = SecretStr("")

    gemini_api_key: SecretStr = SecretStr("")

    openrouter_api_key: SecretStr = SecretStr("")

    # Provider model configuration

    openai_model: str = "gpt-4.1-mini"

    groq_model: str = "openai/gpt-oss-20b"

    gemini_model: str = "gemini-3.1-flash-lite"

    openrouter_model: str = "openrouter/free"

    # Provider execution configuration

    provider_mode: Literal["mock", "live"] = "mock"

    active_providers: str = "groq,gemini"

    provider_connect_timeout: float = Field(
        default=5.0,
        gt=0,
    )

    provider_request_timeout: float = Field(
        default=30.0,
        gt=0,
    )

    provider_max_connections: int = Field(
        default=30,
        ge=1,
    )

    # Internal INR conversion rate for metered costs

    usd_to_inr: Decimal = Field(
        default=Decimal("90.00"),
        gt=0,
        allow_inf_nan=False,
    )

    # Semantic cache settings
    # Lowercase public FAQ question -> exact approved public answer.
    cache_approved_answers: dict[str, str] = Field(default_factory=dict)

    cache_enabled: bool = True

    cache_similarity_threshold: float = Field(
        default=0.95,
        ge=0.0,
        le=1.0,
    )

    cache_ttl_seconds: int = Field(
        default=3600,
        gt=0,
    )

    # Evaluation settings
    eval_enabled: bool = False

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def database_url(self) -> URL:
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.db_user,
            password=self.db_password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()